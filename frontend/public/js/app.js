/* ===================================================================
   Episteme Graph — Learning UI Application Logic
   =================================================================== */

(function () {
  "use strict";

  // ── State ──────────────────────────────────────────────────────────
  const state = {
    token: localStorage.getItem("eg_token") || null,
    username: localStorage.getItem("eg_username") || null,
    role: null,
    courseId: localStorage.getItem("eg_course") || null,
    course: null,        // master_course（不変の教材データ）
    personalLayer: null, // personal_layer（個人の誤解・注釈データ）
    currentTopicId: null,
    chatMessages: [], // {role, content}
    editingMessageId: null, // 機能3: 書き直し中の user メッセージ id（送信で replace_message_id として使う）
    topicMaterial: [], // {id, text, chunk_index, chapter, section}
    topicMaterialNotice: null, // IK-0375: サーバの preparation_notice（事実文）。無ければ null
    // 焦点論文（docs/features/focus_document_design.md）: トピック教材が束ねる論文が1つのときの
    // document_id（サーバの TopicMaterialResponse.document_id）と、discuss 開幕で選んだ論文。
    // どちらも画面文脈の参照で、サーバはスコープとの積でしか使わない。
    topicMaterialDocumentId: null,
    discussFocusDocumentId: null,
    learningSupport: null, // {mode, status_label, origin}
    sending: false,
    checkingUnderstanding: false,
    // P1: 直前の /check 応答が返した course_completed（サーバー正本）。
    // data-advance（サーバー応答なしの前進）経路が完了カードを出す判断に使う。
    // トピック切替・コース切替でリセットする（古いコースの完了状態を持ち越さない）。
    lastCheckCourseCompleted: false,
    // 確認問題の直近の並置結果（是正 F1: 合否は無い）。提出した回答・並置の事実文・
    // 観点・解答例・解説と、本人の自己確認（agreed / disagreed / verdict_wrong）を保持する。
    // モーダルを開き直したとき（議論から「確認問題に戻る」）は白紙のフォームに戻さず
    // この並置を再提示し、「AIと議論して理解を深める」の材料にもする。
    // トピック単位なので切替で破棄する。
    lastCheckReview: null,
    // 確認問題の壁打ちモードが継続中か。true の間は sendMessage が check_scaffold を
    // 補い、AI は解答そのものを提示せず要素の説明と問いかけで支援する。
    // 確認問題モーダルを開き直したとき・トピックを移ったときに false へ戻す。
    checkScaffoldActive: false,
    topicHasAudio: false, // 現トピックに再生可能なキャッシュ済み音声があるか
    topicHasSlides: false, // 現トピックに講義のスライドがあるか（音声なしでもタイマー送りで入れる）
    topicLectureNote: "", // 講義ボタンの事実文（サーバの lecture_note）
    topicStaleLanguage: false, // audio-status.stale_language（表示のみ・判定には使わない）
    // ── 学習者体験レイヤー(B層) Stage M ──
    lastSources: [],        // L1: 直近回答の根拠 tier 一覧 [{source_title, tier}]（類似度の生値は受け取らない）
    lastOverallTier: null,  // L1: 直近回答全体の格
    lastGrounding: null,    // 直近回答の出所分類: course_material | other_material | model_generated
    interestTraces: null,   // L3: UnfinishedQuestionBox（mock）
    tensionDigest: null,    // 違和感ダイジェスト {items: [...]}（TensionMiningAgent Stage 2）
    tensionDeferred: {},    // [あとで] で今セッション中は隠す trace_id の集合
    // ── 構造帰属（Structure-Anchored Questions） ──
    anchorDigest: null,     // 帰属候補ダイジェスト {items: [...]}（StructureAnchorAgent Stage 2）
    anchorDeferred: {},     // [あとで] で今セッション中は隠す trace_id の集合
    anchorNotice: "",       // 直前の確定・却下に対するサーバの事実文（IK-0411。数値・ID なし）
    // ── 誤解メモ（是正 F5: AI 候補 → 本人の3択） ──
    misconceptionDeferred: {}, // [あとで] で今セッション中は隠す entry id の集合
    pendingSelection: null, // 方法A: 「ここについて質問」で選択したテキスト {text, segment_id}
    // discuss モード（論文と話す）のスコープ選択。トピック切替で discuss を離れても
    // 選択値自体は保持する（再入場時に前回の選択を引き継ぐ）。
    discussScope: "course_sources", // "course_sources" | "all_visible"
    // LLM 応答ストリーミング Phase 3-a（llm_response_streaming_design.md §5 / ST9）:
    // サーバが配る機能フラグの鏡。ログイン後に1回だけ取得し、取得失敗・非200 は
    // false のまま（fail-to-current = 従来の JSON 経路だけを使う）。数値は持たない。
    clientFeatures: { chat_streaming: false },
  };

  // 送信直後の描画で「新しい問い」の先頭へスクロールさせるための一時フラグ（state には
  // 含めない。state の一部は永続化されるため、描画専用の transient 値を混ぜない）。
  let _pendingScrollMsgId = null;

  // チャット送信時に教材区画を自動で畳み、対話の外をクリックしたら元の比率に戻す制御。
  // active: 現在畳み中か / prevPx: 復元先の高さ(px) / hadInline: 畳む前から手動調整済み
  // 高さ（inline style）を持っていたか（無ければ復元時に CSS 既定の max-height に戻す）。
  // gen: 圧縮サイクルの世代カウンタ。restoreMaterialRegion の setTimeout 後始末が、
  // その完了を待たずに始まった次の圧縮サイクルへ誤って干渉しないようにするため
  // （setTimeout のクロージャは _matCollapse の可変フィールドを後から読むと
  // 新サイクルの値で上書きされてしまうので、呼び出し時点でローカルに退避して使う）。
  const _matCollapse = { active: false, prevPx: 0, hadInline: false, gen: 0 };

  // 構造帰属: 疑いの様相の1タップ選択肢（サーバの DOUBT_TYPE_LABELS と同語彙。
  // unclassified は提示しない — 未選択のまま閉じれば unclassified が保たれる）。
  var ANCHOR_DOUBT_OPTIONS = [
    { doubt_type: "definition", label: "定義がわからない" },
    { doubt_type: "justification_gap", label: "なぜ成り立つのか" },
    { doubt_type: "premise", label: "前提への疑い" },
    { doubt_type: "prior_conflict", label: "既有知識との衝突" },
    { doubt_type: "scope", label: "どこまで成り立つのか" },
    { doubt_type: "connection", label: "他とどう繋がるのか" },
  ];

  // 🚧 Mock 検知: API レスポンスが mock データを含むか（_mock / mock の両方を許容）。
  function isMock(obj) {
    return !!(obj && (obj._mock === true || obj.mock === true));
  }

  // 🚧 MOCK バッジ。Stage M の mock データに必ず付与し、デモ時に一目で分かるようにする。
  function mockFlag(note) {
    return '<span class="mock-flag" title="' + escHtml(note || "Stage M のモックデータです") + '">🚧 MOCK</span>';
  }

  // L1 tier の表示メタ（ラベル・CSS クラス）。
  var TIER_META = {
    approved: { label: "承認済み", cls: "tier-approved" },
    source: { label: "原典", cls: "tier-source" },
    out_of_source: { label: "参考", cls: "tier-out" },
  };
  function tierMeta(tier) {
    return TIER_META[tier] || TIER_META.out_of_source;
  }
  function tierBadge(tier) {
    var m = tierMeta(tier);
    return '<span class="tier-badge ' + m.cls + '">' + escHtml(m.label) + "</span>";
  }

  // 回答の出所分類（教材 / 別の資料 / 出典を追えないモデル生成）の表示メタ。
  // tier（教員承認状況）とは別軸: 「そもそも教材が使われたか」を示す。
  var GROUNDING_META = {
    course_material: { label: "教材から回答", cls: "grounding-course", icon: "📘" },
    other_material: { label: "別の資料から回答", cls: "grounding-other", icon: "📄" },
    model_generated: { label: "AIの一般知識（出典なし）", cls: "grounding-model", icon: "💭" },
  };
  function groundingMeta(g) {
    return GROUNDING_META[g] || null;
  }
  function groundingBadge(g) {
    var m = groundingMeta(g);
    if (!m) return "";
    return '<span class="grounding-badge ' + m.cls + '">' + m.icon + " " + escHtml(m.label) + "</span>";
  }
  var ORIGIN_LABEL = { course_material: "教材", other_material: "別の資料" };

  function learningSupportStorageKey() {
    return "eg_learning_support:" + (state.courseId || "");
  }

  function saveLearningSupportContext() {
    if (!state.courseId) return;
    if (state.learningSupport && state.learningSupport.origin) {
      localStorage.setItem(learningSupportStorageKey(), JSON.stringify(state.learningSupport));
    } else {
      localStorage.removeItem(learningSupportStorageKey());
    }
  }

  function loadLearningSupportContext() {
    state.learningSupport = null;
    if (!state.courseId) return;
    try {
      var raw = localStorage.getItem(learningSupportStorageKey());
      state.learningSupport = raw ? JSON.parse(raw) : null;
    } catch (_) {
      state.learningSupport = null;
    }
  }

  function setLearningSupportFromResponse(data) {
    if (data && data.origin && data.status_label) {
      state.learningSupport = {
        mode: data.support_mode || "detail_explanation",
        status_label: data.status_label,
        origin: data.origin,
      };
    } else if (data && data.support_mode === "return_to_learning_path") {
      state.learningSupport = null;
    }
    saveLearningSupportContext();
  }

  // ── Learning session (single source of truth) ──────────────────────
  // 学習セッションの「現在位置」を1か所に集約する facade。
  //   anchor  = state.currentTopicId（パス上のトピック）
  //   detour  = state.learningSupport（寄り道。origin に復帰先アンカーを保持）
  //   segment = lectureState.currentSegmentIndex（レクチャー再生位置）
  // 位置情報の読み書きはすべてここを経由し、永続化は learningSupport の
  // localStorage を継続利用する。
  var Session = {
    anchorTopicId: function () { return state.currentTopicId; },
    inDetour: function () {
      return !!(state.learningSupport && state.learningSupport.origin);
    },
    detourOrigin: function () {
      return state.learningSupport ? state.learningSupport.origin : null;
    },
    // detour 中なら support_context を含む payload 断片を返す（型付き送信の補助）。
    contextPayload: function () {
      return Session.inDetour() ? { support_context: state.learningSupport } : {};
    },
    // L2 位置・復帰: いまの正確な読み位置 {topic_id, segment_id, scroll_offset}。
    // 寄り道に入る瞬間にこれを送ると、origin（戻り先）が正確な位置を保持する。
    currentAnchor: function () {
      var area = document.getElementById("chat-area");
      var scroll = area ? Math.round(area.scrollTop) : 0;
      var anchor = { topic_id: state.currentTopicId, scroll_offset: scroll };
      // IK-1122: 区画はレクチャー中（表示している区画が分かるとき）だけ報告する。それ以外で 0 を
      // 既定にしない — サーバの構造帰属が「見ていた区画」と読んでしまう（復帰位置の既定値の流用）。
      if (typeof lectureState !== "undefined" && lectureState.active) {
        anchor.segment_id = lectureState.currentSegmentIndex || 0;
      }
      return anchor;
    },
    // origin（戻り先）の正確な位置へ復帰する（セグメント＋スクロール、ベストエフォート）。
    // レクチャーはデッキ（スライド）基準で進行するため、対象セグメントの先頭スライドへ
    // マッピングしてから復帰する。
    restorePosition: function (anchor) {
      if (!anchor) return;
      if (typeof lectureState !== "undefined" && lectureState.active &&
          typeof anchor.segment_id === "number" && anchor.segment_id > 0 &&
          Array.isArray(lectureState.segments) && lectureState.segments.length &&
          Array.isArray(lectureState.deck) && lectureState.deck.length) {
        var targetSegIdx = Math.min(anchor.segment_id, lectureState.segments.length - 1);
        var deckIdx = 0;
        for (var i = 0; i < lectureState.deck.length; i++) {
          if (lectureState.deck[i].segment_index === targetSegIdx) { deckIdx = i; break; }
        }
        lectureState.currentDeckIndex = deckIdx;
        lectureState.currentSegmentIndex = lectureState.deck[deckIdx].segment_index;
        if (typeof renderLectureStage === "function") renderLectureStage();
      }
      if (typeof anchor.scroll_offset === "number") {
        var area = document.getElementById("chat-area");
        if (area) area.scrollTop = anchor.scroll_offset;
      }
    },
    // 寄り道を終了し、アンカーへ復帰する準備をする（再描画は呼び出し側）。
    clearDetour: function () {
      if (!state.learningSupport) return;
      state.learningSupport = null;
      saveLearningSupportContext();
    },
  };

  // ── discuss モード（「論文と話す」, Phase 1）────────────────────────
  // コースと対等併記の会話モード。バックエンドは予約疑似トピック "_discussion" で
  // 会話を受ける（既存トピックと衝突しない予約キー。find_course_topic は None を
  // 返し、教材フェッチ対象が無いだけで他のトピック遷移処理はそのまま共有できる）。
  var DISCUSS_TOPIC_ID = "_discussion";
  function isDiscussMode() {
    return state.currentTopicId === DISCUSS_TOPIC_ID;
  }

  function parseJwtPayload(token) {
    try {
      var parts = token.split(".");
      if (parts.length !== 3) return null;
      var payload = parts[1].replace(/-/g, "+").replace(/_/g, "/");
      return JSON.parse(atob(payload));
    } catch (e) { return null; }
  }

  if (state.token) {
    var decoded = parseJwtPayload(state.token);
    if (decoded) state.role = decoded.role || "STUDENT";
  }

  // ── API helpers ────────────────────────────────────────────────────
  const API = "/api";

  async function apiFetch(path, opts = {}) {
    const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
    if (state.token) headers["Authorization"] = "Bearer " + state.token;
    const res = await fetch(API + path, { ...opts, headers });
    if (res.status === 401) {
      state.token = null;
      localStorage.removeItem("eg_token");
      // discuss モード（論文と話す）: トークン失効時も discuss 内部状態を残さない。
      if (window.Discuss) window.Discuss.reset();
      // コーパス回遊層: 失効時に前ユーザーの取得結果を残さない（CR1 と同族）。
      if (window.CorpusSea) window.CorpusSea.invalidate();
      // 可視性6軸の事実文（DA3）: 前ユーザーの取得結果を残さない。
      if (window.DisclosureNote) window.DisclosureNote.invalidate();
      renderAuth();
      throw new Error("Unauthorized");
    }
    return res;
  }

  // apiFetch と同じ 401 処理だが Content-Type を強制しない生 fetch（画像 blob 取得用）。
  // 図画像 endpoint は Authorization ヘッダ必須のため <img src> を直接指定できず、
  // fetch + blob + createObjectURL で取得する（admin.js の apiFetchRaw と同じ方式）。
  async function apiFetchRaw(path, opts = {}) {
    const headers = { ...(opts.headers || {}) };
    if (state.token) headers["Authorization"] = "Bearer " + state.token;
    const res = await fetch(API + path, { ...opts, headers });
    if (res.status === 401) {
      state.token = null;
      localStorage.removeItem("eg_token");
      // discuss モード（論文と話す）: トークン失効時も discuss 内部状態を残さない。
      if (window.Discuss) window.Discuss.reset();
      // コーパス回遊層: 失効時に前ユーザーの取得結果を残さない（CR1 と同族）。
      if (window.CorpusSea) window.CorpusSea.invalidate();
      // 可視性6軸の事実文（DA3）: 前ユーザーの取得結果を残さない。
      if (window.DisclosureNote) window.DisclosureNote.invalidate();
      renderAuth();
      throw new Error("Unauthorized");
    }
    return res;
  }

  // discuss 観測基盤（docs/features/discuss_observation_design.md §3）: UI イベントの
  // fire-and-forget 送信。await しない・失敗は握りつぶす（DO6）。レスポンス
  // （{recorded:n}）は学習者に見せないため中身を読まない・DOM にも出さない（DO3）。
  function sendDiscussMetric(event, payload) {
    if (!state.courseId) return;
    apiFetch("/learning/discuss/metric-events", {
      method: "POST",
      body: JSON.stringify({
        events: [{ event: event, course_id: state.courseId, payload: payload || {} }],
      }),
    }).catch(function () { /* fire-and-forget: 失敗は無視 (DO6) */ });
  }

  // ── Auth ───────────────────────────────────────────────────────────
  function renderAuth() {
    let overlay = document.getElementById("auth-overlay");
    if (state.token) {
      if (overlay) overlay.remove();
      return;
    }
    if (overlay) return; // already showing
    removeVersionNoticeBanner();  // ログアウト時に削除予定バナーを残さない
    hideReturnDoor();             // 帰還の扉も他ユーザーのログイン画面に残さない
    hideMarginMarkTip();

    overlay = document.createElement("div");
    overlay.id = "auth-overlay";
    overlay.className = "auth-overlay";
    overlay.innerHTML = `
      <div class="auth-box">
        <h2>Episteme Graph</h2>
        <form id="auth-form">
          <input id="auth-user" type="text" placeholder="ユーザー名" required autocomplete="username">
          <input id="auth-pass" type="password" placeholder="パスワード" required autocomplete="current-password">
          <button type="submit" id="auth-btn">ログイン</button>
        </form>
        <div class="auth-error" id="auth-error"></div>
      </div>
    `;
    document.body.appendChild(overlay);

    document.getElementById("auth-form").addEventListener("submit", async function (e) {
      e.preventDefault();
      const username = document.getElementById("auth-user").value.trim();
      const password = document.getElementById("auth-pass").value;
      const errEl = document.getElementById("auth-error");
      errEl.textContent = "";

      const endpoint = "/auth/login";
      const payload = { username, password };
      try {
        const res = await fetch(API + endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (!res.ok) {
          const data = await res.json().catch(() => ({}));
          errEl.textContent = data.detail || "認証に失敗しました";
          return;
        }
        const data = await res.json();
        state.token = data.access_token;
        state.username = username;
        var decoded = parseJwtPayload(data.access_token);
        state.role = decoded ? (decoded.role || "STUDENT") : "STUDENT";
        localStorage.setItem("eg_token", data.access_token);
        localStorage.setItem("eg_username", username);
        overlay.remove();
        initApp();
      } catch (err) {
        errEl.textContent = "サーバーに接続できません";
      }
    });
  }

  // ── Course Data ────────────────────────────────────────────────────
  async function loadCourses() {
    try {
      const res = await apiFetch("/learning/courses");
      if (res.ok) return await res.json();
    } catch (_) { /* ignore */ }
    return [];
  }

  async function loadCourse(courseId) {
    try {
      const res = await apiFetch("/learning/courses/" + courseId);
      if (res.ok) {
        const data = await res.json();
        // Issue #145: レイヤー型レスポンスを展開する
        if (data && data.master_course) {
          return {
            master: data.master_course,
            personal: data.personal_layer || { misconceptions_by_topic: {}, chat_anchors: {} },
          };
        }
        // 旧形式フォールバック
        return { master: data, personal: { misconceptions_by_topic: {}, chat_anchors: {} } };
      }
    } catch (_) { /* ignore */ }
    return null;
  }

  async function loadProgress(courseId) {
    try {
      const res = await apiFetch("/learning/courses/" + courseId + "/progress");
      if (res.ok) return await res.json();
    } catch (_) { /* ignore */ }
    return null;
  }

  async function loadChatHistory(courseId, topicId) {
    try {
      const res = await apiFetch("/learning/courses/" + courseId + "/topics/" + topicId + "/chat");
      if (res.ok) {
        const data = await res.json();
        return data.history || [];
      }
    } catch (_) { /* ignore */ }
    return [];
  }

  async function clearChatHistory() {
    if (!state.courseId || !state.currentTopicId || state.sending) return;
    if (state.chatMessages.length === 0) return;
    if (!confirm("このトピックの質疑応答履歴を削除します。よろしいですか？")) return;

    var btn = document.getElementById("chat-clear-btn");
    if (btn) btn.disabled = true;
    try {
      const res = await apiFetch(
        "/learning/courses/" + state.courseId + "/topics/" + state.currentTopicId + "/chat",
        { method: "DELETE" }
      );
      if (!res.ok) throw new Error("Delete failed");
      state.chatMessages = [];
      renderChat();
    } catch (err) {
      alert("質疑応答履歴の削除に失敗しました。");
      if (btn) btn.disabled = false;
    }
  }

  // ── 機能3: メッセージの書き直し・削除（以降を削除して再処理） ──────────
  function _findMessageIndexById(msgId) {
    for (var i = 0; i < state.chatMessages.length; i++) {
      if (state.chatMessages[i].id === msgId) return i;
    }
    return -1;
  }

  // 書き直し開始: 対象 user メッセージ本文を入力欄に戻し、送信で以降を差し替える。
  function startEditMessage(msgId) {
    if (state.sending) return;
    var idx = _findMessageIndexById(msgId);
    if (idx === -1 || state.chatMessages[idx].role !== "user") return;
    var input = document.getElementById("chat-input");
    if (input) {
      input.value = state.chatMessages[idx].content || "";
      input.focus();
    }
    state.editingMessageId = msgId;
    showEditIndicator();
  }

  function cancelEditMessage() {
    state.editingMessageId = null;
    var input = document.getElementById("chat-input");
    if (input) input.value = "";
    hideEditIndicator();
  }

  // 入力欄の直前に「書き直し中（送信すると以降を削除して作り直します）」バナーを出す。
  function showEditIndicator() {
    var input = document.getElementById("chat-input");
    if (!input) return;
    var el = document.getElementById("chat-edit-indicator");
    if (!el) {
      el = document.createElement("div");
      el.id = "chat-edit-indicator";
      el.className = "chat-edit-indicator";
      input.parentNode.insertBefore(el, input);
    }
    el.innerHTML = '✏️ 書き直し中 — 送信するとこのメッセージ以降の会話を削除して作り直します ' +
      '<button type="button" id="chat-edit-cancel" class="chat-edit-cancel">取消</button>';
    var cancel = document.getElementById("chat-edit-cancel");
    if (cancel) cancel.addEventListener("click", cancelEditMessage);
  }

  function hideEditIndicator() {
    var el = document.getElementById("chat-edit-indicator");
    if (el) el.remove();
  }

  // 削除: このメッセージ以降の往復を本人の履歴から取り除く（サーバ側で supersede）。
  async function deleteMessageFrom(msgId) {
    if (state.sending || !state.courseId || !state.currentTopicId) return;
    if (!confirm("このメッセージ以降の会話を削除します。よろしいですか？")) return;
    // 書き直し中の対象を消す場合は編集状態も解除
    if (state.editingMessageId === msgId) cancelEditMessage();
    var idx = _findMessageIndexById(msgId);
    try {
      const res = await apiFetch(
        "/learning/courses/" + state.courseId + "/topics/" + state.currentTopicId +
        "/chat/messages/" + encodeURIComponent(msgId),
        { method: "DELETE" }
      );
      if (!res.ok) throw new Error("Delete failed");
      var deleted = null;
      try { deleted = await res.json(); } catch (_) { deleted = null; }
      if (idx !== -1) state.chatMessages = state.chatMessages.slice(0, idx);
      renderChat();
      renderRightPanel();
      // 第 23 波 F2: 取り消した直後に、往復は会話から外れ痕跡は残るという事実文を1行
      // （文言はサーバ = core/label_vocab.py::CHAT_TURN_WITHDRAWN_FACT。ここに書き写さない）。
      if (deleted && typeof deleted.fact === "string") appendSystemNote(deleted.fact);
      refreshMarginMarks();
    } catch (err) {
      alert("メッセージの削除に失敗しました。");
    }
  }

  // 出典タブ「このトピックの論理要素」の材料。教材本文の ⚓ チップと同じ供給元
  // （build_topic_evidence_items の evidence_items）から component 要素だけを拾い、
  // 要素名（title）と要旨（summary）を返す。内部 ID・agent 名は返さない
  // （旧 referenced_sections が学習者に出していたのはそれだけだった）。
  //
  // hasAnchor は「その要素がチャンク本文に ![[component:id]] として埋め込まれているか」で、
  // DOM ではなくチャンクのテキストから判定する（右パネルと教材区画の描画順に依存しない）。
  const _TOPIC_COMPONENT_LIMIT = 12;

  function collectTopicComponentEvidence() {
    const chunks = state.topicMaterial || [];
    const embedded = {};
    chunks.forEach(function (chunk) {
      const text = String((chunk && chunk.text) || "");
      const re = /!\[\[component:([^\]]+)\]\]/g;
      let m;
      while ((m = re.exec(text)) !== null) {
        embedded[normalizeMaterialEvidenceId(m[1])] = true;
      }
    });

    const seen = {};
    const out = [];
    chunks.forEach(function (chunk) {
      ((chunk && chunk.evidence_items) || []).forEach(function (item) {
        if (!item || item.kind !== "component") return;
        const norm = normalizeMaterialEvidenceId(item.id);
        if (!norm || seen[norm]) return;
        const title = item.title || item.label || "";
        if (!title) return; // ラベルの無い要素は出さない（ID だけのカードを作らない）
        seen[norm] = true;
        if (out.length >= _TOPIC_COMPONENT_LIMIT) return;
        const summary = item.summary && item.summary !== title ? item.summary : "";
        out.push({
          ref: "component:" + norm,
          title: title,
          summary: summary,
          hasAnchor: !!embedded[norm],
        });
      });
    });
    return out;
  }

  // 「教材の該当箇所へ」: 本文中の該当チップまでスクロールし、既存のチップ
  // ポップオーバー（component context API）を開く。詳細表示の実装を二重に持たない。
  function jumpToMaterialEvidenceChip(ref) {
    const chip = document.querySelector('.ls-material-evidence-chip[data-evidence-ref="' + ref + '"]');
    if (!chip) return;
    chip.scrollIntoView({ behavior: "smooth", block: "center" });
    chip.click();
  }

  // コーパス回遊層（docs/features/corpus_roaming_design.md §4.2）: コース非依存の
  // 常設入口「論文の海」。コース未選択でも押せる。既存の入口を置き換えず並置し、
  // 自動では開かない・バッジも出さない（CR2 / CR5）。
  function corpusSeaEntryHtml() {
    return '<div class="corpus-sea-entry">' +
      '<button type="button" class="corpus-sea-entry-btn" id="corpus-sea-btn"' +
      ' data-ui-anchor="sidebar.corpus-sea"' +
      ' title="コースに関係なく、閲覧できる論文を分野の地図の上で見わたします">🌊 論文の海</button>' +
      // 紹介の枠（reading_path_design.md §6）: 指導者が宛てた読む順の読み口。押したときだけ開く
      // （自動で開かない・バッジや未読の印を付けない = RP5）。
      '<button type="button" class="corpus-sea-entry-btn rp-entry-btn" id="reading-paths-btn"' +
      ' data-ui-anchor="sidebar.reading-paths"' +
      ' title="指導者があなたに宛てた、読む順と見る所と問いを開きます">📚 紹介された読む順</button>' +
      "</div>";
  }

  function bindCorpusSeaEntry() {
    var btn = document.getElementById("corpus-sea-btn");
    if (btn) {
      btn.addEventListener("click", function () {
        if (window.CorpusSea) window.CorpusSea.open();
      });
    }
    var rpBtn = document.getElementById("reading-paths-btn");
    if (rpBtn) {
      rpBtn.addEventListener("click", function () {
        if (window.ReadingPaths) window.ReadingPaths.open();
      });
    }
  }

  // ── Render: Sidebar ────────────────────────────────────────────────
  function renderSidebar() {
    const sb = document.getElementById("sidebar");
    if (!state.course) {
      sb.innerHTML = corpusSeaEntryHtml() + '<div class="sb-hd">コースを選択してください</div>';
      bindCorpusSeaEntry();
      return;
    }
    const course = state.course;
    // P1: リロード後の復元。サーバー正本の progress（loadAndRenderCourse が
    // course.progress に格納する）から、確認済みトピックと全完了状態を控えめに示す
    // （件数・割合は数値として出さない設計不変条項に従う）。
    const progress = course.progress || {};
    const completedTopicIds = Array.isArray(progress.completed_topic_ids) ? progress.completed_topic_ids : [];

    // discuss モード（論文と話す）二枚看板: 「順番に学ぶ」（現行逐次型）と
    // 「論文と議論」を同じ視覚的重みで並べる（設計 §3.2）。表示形態は2枚のカードでは
    // なく1つのセグメントコントロール（等重は維持したまま、絵文字＋長い文字列による
    // 2行折り返しをやめて高さを詰める）。ラベルは短縮するが、アイコンのみにはしない
    // （初見で意味が取れなくなるため）。
    const discussActive = isDiscussMode();
    // コーパス回遊層の入口はコースの学び方の切替とは別レイヤーなので、二枚看板の
    // 外（上）に置く。等重の二枚看板の並びには手を入れない。
    let html = corpusSeaEntryHtml();
    html += '<div class="discuss-mode-switch" role="group" aria-label="学び方の切替">' +
      '<button type="button" class="discuss-mode-btn' + (!discussActive ? " active" : "") +
      '" id="discuss-mode-sequential-btn" data-ui-anchor="sidebar.mode-sequential"' +
      ' aria-pressed="' + (!discussActive ? "true" : "false") + '"' +
      ' title="コースの教材をトピック順にたどります">順番に学ぶ</button>' +
      '<button type="button" class="discuss-mode-btn' + (discussActive ? " active" : "") +
      '" id="discuss-mode-discuss-btn" data-ui-anchor="sidebar.mode-discuss"' +
      ' aria-pressed="' + (discussActive ? "true" : "false") + '"' +
      ' title="トピックに縛られず、この論文について話します">論文と議論</button>' +
      "</div>";
    // インスペクト・モード（学習UI再編 Phase 2, §5.2）: コースツリー領域全体を
    // 1つの UI 論理アンカーとして扱う（個々のトピック行までは分解しない）。
    html += '<div data-ui-anchor="sidebar.course-tree">';
    html += '<div class="sb-hd">コースツリー</div>';
    html += '<div class="course-tree-title">' + escHtml(course.title || "コース") + '</div>';
    if (progress.course_completed) {
      html += '<div class="course-tree-done">全トピックの確認を終えています</div>';
    }

    (course.chapters || []).forEach(function (ch, ci) {
      const chNum = ci + 1;
      const chActive = (course.topics || []).some(function (t) {
        return t.chapter_index === ci && t.id === state.currentTopicId;
      });
      const chStatus = ch.status || "locked";
      const dotClass = chStatus === "completed" ? "dot-g" : chStatus === "in_progress" ? "dot-b" : "dot-x";
      const style = chStatus === "locked" ? ' style="color:var(--color-text-tertiary)"' : "";

      html += '<div class="ni' + (chActive ? " act" : "") + '"' + style + '>';
      html += '<span class="num">' + chNum + "</span>" + escHtml(ch.title);
      html += '<span class="dot ' + dotClass + '"></span></div>';

      // Sub-topics
      (course.topics || []).filter(function (t) { return t.chapter_index === ci; }).forEach(function (t) {
        const tActive = t.id === state.currentTopicId;
        const tStatus = t.status || "locked";
        const cls = tActive ? "ni sub act" : tStatus === "locked" ? "ni sub lk" : "ni sub";
        const dotCls = tStatus === "completed" ? "dot-g" : tStatus === "in_progress" ? "dot-b" : "dot-x";

        // Issue #145 / 是正 F5: 誤解メモは「AI が提案した候補」と「本人が確定したもの」を
        // 区別して示す。候補は件数を出さず印だけにする（判決の数を積み上げない）。
        const personalLayer = state.personalLayer || {};
        const misconsByTopic = personalLayer.misconceptions_by_topic || {};
        const misconEntries = misconsByTopic[t.id] || [];
        const misconConfirmed = misconEntries.filter(isConfirmedMisconception).length;
        const misconCandidates = misconEntries.filter(isCandidateMisconception).length;
        const annotationBadge = misconConfirmed > 0
          ? '<span class="mc-badge" title="' + misconConfirmed + '件の誤解メモを自分で確定しています">⚑ ' + misconConfirmed + '</span>'
          : misconCandidates > 0
            ? '<span class="mc-badge mc-badge-candidate" title="AI が訂正を提案した箇所があります（未確認）">⚑</span>'
            : "";
        const support = state.learningSupport;
        const supportOrigin = support && support.origin;
        const supportBadge = supportOrigin && supportOrigin.topic_id === t.id
          ? '<span class="learning-support-badge" title="' + escHtml(supportOrigin.topic_title || t.title) + ' から派生した説明です">' +
              escHtml(support.status_label || "詳細説明中") + '</span>'
          : "";

        const doneBadge = completedTopicIds.indexOf(t.id) !== -1
          ? '<span class="ni-done" title="確認済み">✓</span>'
          : "";

        // 第 23 周（第 3 波）: 目次の状態はサーバの status_label（確認済み / 学習中 /
        // まだ順番が来ていません（開けます））を title に出す（ドットの色だけに頼らない）。
        const tStatusTitle = t.status_label ? ' title="' + escHtml(t.status_label) + '"' : "";
        html += '<div class="' + cls + '" data-topic="' + t.id + '"' + tStatusTitle + ' style="padding-left:36px">';
        html += escHtml(t.title) + annotationBadge + supportBadge + doneBadge;
        html += '<span class="dot ' + dotCls + '" style="margin-left:auto"></span></div>';
      });
    });
    html += "</div>"; // data-ui-anchor="sidebar.course-tree" 終わり

    // Concept map
    html += '<div class="sb-hd" style="margin-top:14px">概念マップ</div><div class="ct">';
    (course.concepts || []).forEach(function (c) {
      const sCls = c.status === "mastered" ? "ct-i ms" :
                   c.status === "learning" ? "ct-i cur" : "ct-i fut";
      const icon = c.children && c.children.length > 0 ? (c.expanded ? "-" : "+") : "";
      html += '<div class="' + sCls + '" data-concept="' + escHtml(c.name) + '">';
      html += '<span class="ct-ind">' + icon + "</span>" + escHtml(c.name) + "</div>";
      if (c.expanded && c.children) {
        c.children.forEach(function (child) {
          html += '<div class="ct-i ct-sub"><span class="ct-ind"></span>' + escHtml(child) + "</div>";
        });
      }
    });
    html += "</div>";

    sb.innerHTML = html;

    // コーパス回遊層（論文の海）の常設入口の配線
    bindCorpusSeaEntry();

    // discuss モード二枚看板の配線
    var seqModeBtn = document.getElementById("discuss-mode-sequential-btn");
    if (seqModeBtn) seqModeBtn.addEventListener("click", goToSequentialLearning);
    var discussModeBtn = document.getElementById("discuss-mode-discuss-btn");
    if (discussModeBtn) discussModeBtn.addEventListener("click", function () { enterDiscussMode(); });

    // Bind topic clicks
    sb.querySelectorAll("[data-topic]").forEach(function (el) {
      el.addEventListener("click", function () {
        var tid = this.getAttribute("data-topic");
        // N32: ロック表示（グレー/鍵）のトピックも遷移は従来どおり許可する
        // （押し付けない原則）。視覚と挙動の齟齬は一行の事実文で埋める。
        maybeShowLockedTopicFact(tid);
        selectTopic(tid);
      });
    });

    // 分野の地図 (Issue F-1): 学習パスパネル下部の常設ミニマップ。
    // 骨格を同梱したカートリッジでのみ表示される (なければ領域ごと非表示)。
    if (window.AtlasMinimap) window.AtlasMinimap.mount(sb);
  }

  // 一行の事実文トースト。評価・催促の語彙を使わず、事実のみを短く示して自動で消える。
  // 常に最新1枚のみ（連打で積み重ねない）。
  var _factToastTimer = null;
  function showFactToast(message) {
    var existing = document.getElementById("fact-toast");
    if (existing) existing.remove();
    if (_factToastTimer) { clearTimeout(_factToastTimer); _factToastTimer = null; }
    var div = document.createElement("div");
    div.id = "fact-toast";
    div.className = "fact-toast";
    div.setAttribute("role", "status");
    div.textContent = message;
    document.body.appendChild(div);
    _factToastTimer = setTimeout(function () {
      div.remove();
      _factToastTimer = null;
    }, 4000);
  }

  // N32: ロック表示のトピックをクリックしたとき、視覚（鍵/グレー）と挙動（遷移可）の
  // 齟齬を一行の事実文で埋める。遷移自体は従来どおり許可する（押し付けない原則）。
  // 「前のトピックの確認が未完了です」が事実であるときだけ表示する
  // （前のトピックが確認済みなら表示が古いだけなので何も出さない — fail-closed）。
  function maybeShowLockedTopicFact(topicId) {
    if (!state.course) return;
    var topics = state.course.topics || [];
    var idx = -1;
    for (var i = 0; i < topics.length; i++) {
      if (topics[i].id === topicId) { idx = i; break; }
    }
    if (idx <= 0) return; // 先頭トピック・不明トピックには「前のトピック」が無い
    var topic = topics[idx];
    if ((topic.status || "locked") !== "locked") return;
    if (topic.id === state.currentTopicId) return;
    var progress = state.course.progress || {};
    if (progress.course_completed) return;
    var completed = Array.isArray(progress.completed_topic_ids) ? progress.completed_topic_ids : [];
    if (completed.indexOf(topic.id) !== -1) return; // 本人確認済み（ロック表示が古いだけ）
    var prev = topics[idx - 1];
    if (!prev || prev.status === "completed" || completed.indexOf(prev.id) !== -1) return;
    showFactToast("前のトピックの確認が未完了です");
  }

  // ── Render: Chat ───────────────────────────────────────────────────
  function getCurrentTopic() {
    if (!state.course || !state.currentTopicId) return null;
    return (state.course.topics || []).find(function (t) { return t.id === state.currentTopicId; }) || null;
  }

  function _renderInitialSuggestions() {
    var courseTitle = state.course ? escHtml(state.course.title || "") : "";

    // 順路の前進は上部の教材＋「確認して次へ」で行う。ここでは順路と紛らわしい
    // 「学習を開始する」ボタンは出さず、前提知識の確認とフリー質問だけを促す。
    var html = '<div class="mg ai">';
    html += "「" + courseTitle + "」の学習サポートへようこそ！<br>";
    html += "上の教材を読み進めながら、分からない点は質問してください。次のセクションへは「確認して次へ」で進めます。";
    html += "</div>";
    html += '<div class="initial-suggestions">';
    html += '<button class="suggest-btn initial-suggest-btn" data-suggest="このコースに必要な前提知識を確認する" data-support-action="check_prerequisites">';
    html += "このコースに必要な前提知識を確認する</button>";
    html += "</div>";
    return html;
  }

  function renderChat() {
    const ca = document.getElementById("chat-area");
    if (!state.course || !state.currentTopicId) {
      ca.innerHTML = '<div class="mg ai" style="color:var(--color-text-tertiary)">左のサイドバーからトピックを選択してください。</div>';
      renderMaterialRegion();
      renderModeBar();
      renderDiscussBar();
      applyDiscussLayout();
      return;
    }

    let html = "";

    // 教材は上部の「教材区画」に分離（renderMaterialRegion）。ここはチャット（探索）のみ。
    // 初期状態（チャット履歴なし）ならサジェストUIを表示（discuss モードは前提知識確認の
    // ボタンが文脈に合わないため、専用の素直な一言に差し替える）。
    if (state.chatMessages.length === 0 && !state.sending) {
      html += isDiscussMode() ? _renderDiscussInitialGreeting() : _renderInitialSuggestions();
    }

    state.chatMessages.forEach(function (msg) {
      // 「この問いに戻る」のジャンプ先アンカー（id を持つメッセージのみ）。
      var idAttr = msg.id ? ' id="msg-' + escHtml(msg.id) + '"' : "";
      if (msg.role === "user") {
        var anchorChip = "";
        // 構造帰属（方法A）: この問いが指した構造要素のチップ（learner_selected）
        if (msg.structure_anchor && msg.structure_anchor.anchor_label) {
          anchorChip = '<div style="font-size:11px;opacity:.75;margin-top:4px">📍 ' +
            escHtml(msg.structure_anchor.anchor_label) + '</div>';
        }
        // 機能3: 書き直し（✏️）/ 以降削除（🗑）。id を持つメッセージのみ・送信中は出さない。
        var msgActions = "";
        if (msg.id && !state.sending) {
          msgActions = '<div class="mg-actions">' +
            '<button class="mg-act-btn" data-edit-msg="' + escHtml(msg.id) + '" title="このメッセージを書き直す">✏️</button>' +
            '<button class="mg-act-btn" data-del-msg="' + escHtml(msg.id) + '" title="このメッセージ以降を削除">🗑</button>' +
            '</div>';
        }
        html += '<div class="mg usr"' + idAttr + '>' + escHtml(msg.content) + anchorChip + msgActions + "</div>";
      } else {
        // discuss モード（論文と話す）: 開幕の「議論のきっかけ」を LLM 非経由で置いた
        // アシスタントの問い（discussPostSeedPrompt）。学習者に「次はあなたが書く」と
        // 分かるよう、控えめな装飾と1行の事実文を添える（煽らない, DM6）。
        var seedCls = msg.discuss_prompt ? " discuss-prompt" : "";
        var seedHint = msg.discuss_prompt
          ? '<div class="discuss-prompt-hint">この問いに、あなたの考えを書いてください。</div>'
          : "";
        // 応答の骨格（RS3）: 末尾の問い返しの独立段落は renderAiContent が描く。
        html += '<div class="mg ai' + seedCls + '"' + idAttr + '>' + renderMirrorBlock(msg) +
          renderAiContent(msg.content, msg) +
          seedHint + renderAnchorConfirmPrompt(msg) + "</div>";
      }
    });

    if (state.sending) {
      html += '<div class="mg ai"><div class="typing"><span></span><span></span><span></span></div></div>';
    }

    ca.innerHTML = html;
    // 機能1: 送信直後は回答末尾ではなく「新しい問い」の先頭へ着地させる（長文回答で
    // 本文の頭が見えなくなる問題への対処）。それ以外（トピック切替・履歴ロード・
    // 送信中の typing 表示など）は従来どおり最下部へスクロールする。
    if (_pendingScrollMsgId) {
      var _scrollTargetEl = document.getElementById("msg-" + _pendingScrollMsgId);
      if (_scrollTargetEl) {
        var _scrollTop = _scrollTargetEl.getBoundingClientRect().top - ca.getBoundingClientRect().top + ca.scrollTop - 8;
        if (typeof ca.scrollTo === "function") {
          ca.scrollTo({ top: _scrollTop, behavior: "smooth" });
        } else {
          ca.scrollTop = _scrollTop;
        }
      } else {
        ca.scrollTop = ca.scrollHeight;
      }
      _pendingScrollMsgId = null;
    } else {
      ca.scrollTop = ca.scrollHeight;
    }
    var clearBtn = document.getElementById("chat-clear-btn");
    if (clearBtn) clearBtn.disabled = !state.course || !state.currentTopicId || state.sending || state.chatMessages.length === 0;

    // 出典チップ: クリックで該当チャンク全文（数式込み）をポップアップ表示。
    ca.querySelectorAll(".src-cite").forEach(function (el) {
      el.addEventListener("click", function () { openSourcePopup(this); });
      el.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openSourcePopup(this); }
      });
    });

    // 鏡面化（EX-3b / §3 精査⑤）: 訂正チップは入力欄への文言プリフィルのみ。
    // API は呼ばない — 送信は本人の通常発話として既存の tension/anchor の弁に流れる。
    ca.querySelectorAll("[data-mirror-prefill]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var input = document.getElementById("chat-input");
        if (!input) return;
        input.value = this.getAttribute("data-mirror-prefill") || "";
        input.focus();
        if (typeof input.setSelectionRange === "function") {
          input.setSelectionRange(input.value.length, input.value.length);
        }
      });
    });

    // 入口統合 Phase 1（§6）: 様相の訂正チップ。既存の書き直し経路に相乗りする
    // （新しい API パスは作らない）。押した 1 往復にだけ効く。
    ca.querySelectorAll("[data-stance-correct]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        correctStance(this.getAttribute("data-reply-to"), this.getAttribute("data-stance-correct"));
      });
    });

    // 構造帰属（方法C）: 回答末尾の1タップ様相選択（選択がそのまま帰属の確定になる）。
    ca.querySelectorAll("[data-anchor-prompt-doubt]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var traceId = this.getAttribute("data-anchor-prompt-trace");
        var doubt = this.getAttribute("data-anchor-prompt-doubt");
        markAnchorPromptDone(traceId);
        if (doubt) confirmAnchor(traceId, doubt);
        renderChat();
      });
    });

    // 機能3: メッセージの書き直し・削除ボタンを配線
    ca.querySelectorAll("[data-edit-msg]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        startEditMessage(this.getAttribute("data-edit-msg"));
      });
    });
    ca.querySelectorAll("[data-del-msg]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        deleteMessageFrom(this.getAttribute("data-del-msg"));
      });
    });

    // Bind suggest buttons (drill-down + initial suggestions)
    ca.querySelectorAll(".suggest-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var suggest = this.getAttribute("data-suggest") || this.textContent.replace(/\s*↗$/, "");
        var payload = {};
        var supportAction = this.getAttribute("data-support-action") || "";
        if (supportAction === "return_to_learning_path") {
          var origin = Session.detourOrigin();
          var targetTopicId = this.getAttribute("data-target-topic-id") ||
            (origin && origin.topic_id);
          returnToLearningPath(targetTopicId);
          return;
        }
        if (supportAction) payload.support_action = supportAction;
        Object.assign(payload, Session.contextPayload());
        // discuss モード（論文と話す）Phase 2: 分岐チップ（深掘り／横展開）。チップ自体は
        // discuss.js の renderBranchChips が生成するが、送信はこの汎用配線に相乗りする
        // ため、観測イベントもここで拾う（data-discuss-branch は discuss.js 側で付与）。
        var discussBranch = this.getAttribute("data-discuss-branch");
        if (discussBranch === "deep") sendDiscussMetric("branch_deep_clicked", {});
        else if (discussBranch === "wide") sendDiscussMetric("branch_wide_clicked", {});
        sendMessage(suggest, payload);
      });
    });

    // 分野の地図 (Issue C-3): 学習パス提案カードの三択と「自分で繋ぐ」を配線
    bindAtlasPathCards(ca);

    // Render KaTeX for any remaining raw LaTeX (fallback)
    if (window.renderMathInElement) {
      try {
        const autoRenderOpts = {
          delimiters: [
            { left: "$$", right: "$$", display: true },
            { left: "\\[", right: "\\]", display: true },
            { left: "\\(", right: "\\)", display: false },
            { left: "$", right: "$", display: false },
          ],
          throwOnError: false,
        };
        window.renderMathInElement(ca, window.EGMath ? window.EGMath.autoRenderOptions(autoRenderOpts) : autoRenderOpts);
      } catch (e) { /* KaTeX not yet loaded */ }
    }

    // 教材区画（本筋）とモードバー（現在地）を更新する。
    renderMaterialRegion();
    renderModeBar();
    renderDiscussBar();
    applyDiscussLayout();
  }

  // ── 構造帰属（方法A）: 教材区画のテキスト選択 →「ここについて質問」 ──
  // 選択テキストは次の1問にだけ selection_text として添えられ、learner_selected の
  // 明示アンカー（ground truth）として同期記録される。

  function clearPendingSelection() {
    state.pendingSelection = null;
    var chip = document.getElementById("anchor-selection-chip");
    if (chip) chip.remove();
  }

  // 入力欄の直前に「選択中: …」チップを出す（解除可能）。
  function showPendingSelectionChip() {
    var input = document.getElementById("chat-input");
    if (!input || !state.pendingSelection) return;
    var chip = document.getElementById("anchor-selection-chip");
    if (!chip) {
      chip = document.createElement("div");
      chip.id = "anchor-selection-chip";
      chip.style.cssText =
        "font-size:11px;padding:4px 8px;margin:0 0 4px;border-radius:6px;" +
        "background:var(--color-bg-secondary,#f3f4f6);display:flex;align-items:center;gap:6px";
      input.parentNode.insertBefore(chip, input);
    }
    var t = state.pendingSelection.text;
    chip.innerHTML = '📍 ここについて質問: <span style="opacity:.8">' +
      escHtml(t.length > 40 ? t.slice(0, 40) + "…" : t) + '</span>' +
      '<button class="lx-ghost secondary" id="anchor-selection-clear" style="margin-left:auto">解除</button>';
    chip.querySelector("#anchor-selection-clear").addEventListener("click", clearPendingSelection);
  }

  function hideSelectionAskButton() {
    var b = document.getElementById("anchor-ask-btn");
    if (b) b.remove();
  }

  // ── 理解サイクル Phase 1（ANCHOR, docs/features/understanding_cycle_design.md §5.4）──
  // 4つの軽量アンカー。新機構にせず既存 structure_anchor 経路A（learner_selected・
  // 同期・非LLM）への語彙マッピングで実装する（裁定 §1-4）。確認ダイアログは出さず
  // 1タップで確定する（軽さが本体）。
  var QUICK_ANCHOR_OPTIONS = [
    { quick_label: "curious", label: "気になる" },
    { quick_label: "not_yet", label: "まだ分からない" },
    { quick_label: "return_later", label: "あとで戻る" },
    { quick_label: "connects", label: "何かとつながりそう" },
  ];

  async function postCycleAnchor(payload) {
    try {
      var res = await apiFetch("/learning/courses/" + state.courseId + "/cycle/anchor", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      var ok = !!(res && res.ok);
      if (ok) refreshMarginMarks();
      return ok;
    } catch (_) {
      return false;
    }
  }

  // 印を残した直後の小さな確認表示（数値は出さない。しばらくすると自動で消える）。
  function showQuickAnchorToast(rect) {
    var toast = document.createElement("div");
    toast.className = "quick-anchor-toast";
    toast.textContent = "印を残しました";
    toast.style.left = Math.round(rect.left) + "px";
    toast.style.top = Math.round(rect.bottom + 6) + "px";
    document.body.appendChild(toast);
    setTimeout(function () { toast.remove(); }, 1500);
  }

  function hideQuickAnchorPopover() {
    var p = document.getElementById("quick-anchor-popover");
    if (p) p.remove();
  }

  // 学ぶ単位 P2-7（設計 §8）: 選択範囲が属する教材区画の番号を返す。決まらなければ
  // null（0 を既定にしない — 痕跡の anchor_id が全部 seg_0 になっていた原因。
  // null のときはサーバが教材本文との逐語一致で解決し、それでも決まらなければ
  // 「場所は不明」のまま記録する）。レクチャー再生中は表示中スライドの区画が正。
  function selectionSegmentIndex(range) {
    try {
      if (typeof lectureState !== "undefined" && lectureState.active) {
        var lseg = lectureState.currentSegmentIndex;
        return (typeof lseg === "number") ? lseg : null;
      }
      if (!range) return null;
      var node = range.commonAncestorContainer;
      var el = (node && node.nodeType === 1) ? node : (node ? node.parentElement : null);
      var host = (el && el.closest) ? el.closest("[data-segment-index]") : null;
      if (!host) return null;
      var idx = parseInt(host.getAttribute("data-segment-index"), 10);
      return isNaN(idx) ? null : idx;
    } catch (e) {
      return null;
    }
  }

  // 教材区画（#material-body）内のテキスト選択にフローティングボタンを出す。
  function initSelectionAnchor() {
    if (document._anchorSelectionWired) return;
    document._anchorSelectionWired = true;
    document.addEventListener("mouseup", function () {
      // click 直後に selection が確定するのを待つ
      setTimeout(function () {
        hideSelectionAskButton();
        hideQuickAnchorPopover();
        var body = document.getElementById("material-body");
        var sel = window.getSelection();
        var text = sel ? String(sel.toString() || "").trim() : "";
        if (!body || !text || text.length < 4 || text.length > 300) return;
        if (!sel.rangeCount) return;
        var range = sel.getRangeAt(0);
        if (!body.contains(range.commonAncestorContainer)) return;
        var rect = range.getBoundingClientRect();
        var btn = document.createElement("button");
        btn.id = "anchor-ask-btn";
        btn.textContent = "ここについて質問";
        btn.style.cssText =
          "position:fixed;z-index:1000;left:" + Math.round(rect.left) + "px;" +
          "top:" + Math.round(rect.bottom + 6) + "px;font-size:12px;padding:4px 10px;" +
          "border-radius:14px;border:1px solid var(--color-border,#ccc);" +
          "background:var(--color-bg,#fff);box-shadow:0 2px 8px rgba(0,0,0,.15);cursor:pointer";
        // mousedown で選択が消えるのを防ぐ
        btn.addEventListener("mousedown", function (e) { e.preventDefault(); });
        btn.addEventListener("click", function () {
          var seg = selectionSegmentIndex(range);
          state.pendingSelection = { text: text, segment_id: seg };
          hideSelectionAskButton();
          hideQuickAnchorPopover();
          showPendingSelectionChip();
          var input = document.getElementById("chat-input");
          if (input) input.focus();
        });
        document.body.appendChild(btn);

        // 理解サイクル ANCHOR: 選択直後に軽量アンカー4ボタンも併設する
        // （既存の「ここについて質問」導線は不変・隣に並べるだけ）。
        var popover = document.createElement("div");
        popover.id = "quick-anchor-popover";
        popover.style.left = Math.round(rect.left) + "px";
        popover.style.top = Math.round(rect.bottom + 34) + "px";
        QUICK_ANCHOR_OPTIONS.forEach(function (opt) {
          var qbtn = document.createElement("button");
          qbtn.type = "button";
          qbtn.className = "quick-anchor-btn";
          qbtn.textContent = opt.label;
          qbtn.addEventListener("mousedown", function (e) { e.preventDefault(); });
          qbtn.addEventListener("click", async function () {
            var seg = selectionSegmentIndex(range);
            var anchorPayload = {
              quick_label: opt.quick_label,
              topic_id: state.currentTopicId,
              selection_text: text,
            };
            // 区画が決まらなければキー自体を送らない（0 を既定にしない）。
            if (seg !== null) anchorPayload.selection_segment_id = seg;
            var ok = await postCycleAnchor(anchorPayload);
            sendDiscussMetric("cycle_anchor_quick", {});
            hideSelectionAskButton();
            hideQuickAnchorPopover();
            var activeSel = window.getSelection();
            if (activeSel && activeSel.removeAllRanges) activeSel.removeAllRanges();
            if (ok) showQuickAnchorToast(rect);
          });
          popover.appendChild(qbtn);
        });
        document.body.appendChild(popover);
      }, 0);
    });
    document.addEventListener("mousedown", function (e) {
      if (e.target && e.target.id === "anchor-ask-btn") return;
      if (e.target && e.target.closest && e.target.closest("#quick-anchor-popover")) return;
      hideSelectionAskButton();
      hideQuickAnchorPopover();
    });
  }

  // 理解サイクル Phase 1（ANCHOR, §5.4）: 教材区画フッタの常設ストリップ。
  // 選択ポップオーバーと同じ4ボタン・同じ API を使い、テキスト選択が無くても
  // 押せる（縮退は selection_segment_id 省略＝サーバ側でチャンク単位に縮退）。
  function initQuickAnchorStrip() {
    var strip = document.getElementById("quick-anchor-strip");
    if (!strip) return;
    strip.querySelectorAll("[data-quick-anchor]").forEach(function (btn) {
      btn.addEventListener("click", async function () {
        var quickLabel = this.getAttribute("data-quick-anchor");
        var anchor = Session.currentAnchor() || {};
        var payload = { quick_label: quickLabel, topic_id: state.currentTopicId };
        if (anchor.segment_id) payload.selection_segment_id = anchor.segment_id;
        var ok = await postCycleAnchor(payload);
        sendDiscussMetric("cycle_anchor_quick", {});
        if (ok) showQuickAnchorToast(this.getBoundingClientRect());
      });
    });
  }

  // コース・トピック選択時のみ表示する（discuss モード中も表示。次へボタンと違い
  // 順路の概念に依存しないため isDiscussMode() では隠さない）。
  function updateQuickAnchorStrip() {
    var strip = document.getElementById("quick-anchor-strip");
    if (!strip) return;
    strip.hidden = !(state.course && state.currentTopicId);
    // 精読モードのトグル（第 2 波 V3'）も同じ「コース・トピック選択時のみ」の規則で出す。
    syncPrecisionToggle();
    // 動かして確かめる（§14.4）: 同じ「コース・トピック選択時のみ」の規則でボタンを合わせる。
    if (window.SimulationLab) window.SimulationLab.setContext();
  }

  // 理解サイクル Phase 1（精読モード, §4.3/§5.3）: コース単位のクライアント設定。
  // サーバ側に学習者設定テーブルを作らない（v1。オフにすれば痕跡だけが残る）。
  function precisionReadingStorageKey(courseId) {
    return "eg_precision_reading:" + (courseId || state.courseId || "");
  }

  // 第 23 波 F3: 精読トグルを押した直後に出す事実文（状態と、次に何が変わるか）。
  const PRECISION_FACT_ON =
    "精読モード: ON。論文と議論の開幕で、予想を書く欄が開いた状態で始まります。";
  const PRECISION_FACT_OFF =
    "精読モード: OFF。予想を書く欄は、開幕の「予想してから開く」から開けます。";

  function isPrecisionReadingOn(courseId) {
    try {
      return localStorage.getItem(precisionReadingStorageKey(courseId)) === "1";
    } catch (_) {
      return false;
    }
  }

  // 精読トグル（教材区画の見出し行・順番に学ぶ / 議論の両方で同じ 1 つ）の表示と押下状態。
  // コース切替でも現在コースの保存値を反映し直す（別コースの状態を持ち越して見せない）。
  function syncPrecisionToggle() {
    var toggle = document.getElementById("cycle-precision-toggle");
    if (!toggle) return;
    toggle.hidden = !(state.course && state.currentTopicId);
    toggle.setAttribute("aria-pressed", isPrecisionReadingOn() ? "true" : "false");
    // 押した直後の事実文（入力欄の上の 1 行）は、コースかトピックが変わったら下げる
    // （別の文脈に前の操作の文を残さない）。
    var key = (state.courseId || "") + "|" + (state.currentTopicId || "");
    if (key !== precisionFactContextKey) {
      precisionFactContextKey = key;
      var fact = document.getElementById("cycle-precision-fact");
      if (fact) { fact.hidden = true; fact.textContent = ""; }
    }
  }
  var precisionFactContextKey = "";

  function setPrecisionReadingOn(on) {
    try {
      localStorage.setItem(precisionReadingStorageKey(), on ? "1" : "0");
    } catch (_) { /* noop */ }
  }

  // ── 帰還の扉（再入口インレイ, docs/features/return_door_design.md §2.1）──────
  // コース選択後のメインビュー最上部に、本人の書き置き（leave_note）・持ち越しの問い
  // （carryover）・最後に確定した引っかかり（last_tension）の逐語のみを表示する。
  //  - RD1: 本人の言葉のみ・AI要約ゼロ。描画は textContent だけで行う（HTML 注入経路なし）。
  //  - RD2: 経過日数を出さない。トリガーは本人の再訪のみ。
  //  - RD3: 書かなければ何も出ない。empty・取得失敗はインレイ自体を描画しない（fail-closed）。
  //  - RD5: 件数・日数を出さない。
  // 取得はコース読込（loadAndRenderCourse）につき1回のみ（ポーリング禁止・setInterval 禁止）。
  // 閉じる（×）は当該セッション中のメモリ内フラグのみで、localStorage には永続化しない。
  const returnDoorDismissed = new Set();

  function hideReturnDoor() {
    const inlay = document.getElementById("return-door");
    if (!inlay) return;
    inlay.hidden = true;
    inlay.textContent = "";
  }

  function renderReturnDoor(data) {
    const inlay = document.getElementById("return-door");
    if (!inlay) return;
    inlay.textContent = "";
    // 提示順は固定: 書き置き → 持ち越しの問い → 最後に確定した引っかかり（各1行・逐語）。
    const rows = [
      ["あなたの書き置き", data.leave_note],
      ["持ち越しの問い", data.carryover],
      ["最後に確定した引っかかり", data.last_tension],
    ];
    let rendered = 0;
    rows.forEach(function (pair) {
      const item = pair[1];
      const text = (item && typeof item.text === "string") ? item.text.trim() : "";
      if (!text) return;
      const row = document.createElement("div");
      row.className = "return-door-row";
      const label = document.createElement("span");
      label.className = "return-door-label";
      label.textContent = pair[0];
      const body = document.createElement("span");
      body.className = "return-door-text";
      body.textContent = text; // 逐語のみ（RD1）。title も同じ逐語（全文確認用）。
      body.title = text;
      row.appendChild(label);
      row.appendChild(body);
      inlay.appendChild(row);
      rendered += 1;
    });
    if (rendered === 0) {
      hideReturnDoor(); // 空の枠を出さない（RD3）
      return;
    }
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "return-door-close";
    closeBtn.title = "閉じる";
    closeBtn.textContent = "×";
    closeBtn.addEventListener("click", function () {
      returnDoorDismissed.add(state.courseId); // メモリ内のみ（セッション中は再表示しない）
      hideReturnDoor();
    });
    inlay.appendChild(closeBtn);
    inlay.hidden = false;
  }

  async function loadReturnDoor() {
    hideReturnDoor();
    const cid = state.courseId;
    if (!cid || returnDoorDismissed.has(cid)) return;
    let data = null;
    try {
      const res = await apiFetch("/learning/courses/" + cid + "/cycle/return-door");
      if (res.ok) data = await res.json();
    } catch (_) {
      data = null;
    }
    if (!data || data.empty) return; // fail-closed: 何も出さない
    if (state.courseId !== cid) return; // コース切替後の遅延応答を破棄
    renderReturnDoor(data);
  }

  // ── 欄外の印（return_door_design.md §2.3）─────────────────────────────
  // 教材区画の右余白に、本人の確定痕跡（どこへの問いかを確定した問い・引き受けた
  // 引っかかり・教材に付けた印）を「段差でつまずく人」の淡いアイコンで縦に並べる（旧: ● の点。何の印か
  // 伝わらないという指摘を受けて図案化した）。新しい順に最大 MARGIN_MARKS_MAX 点・数は
  // 表示しない（RD5）。map_excluded の行は表示しない（既存の訂正操作を尊重）。
  // 素材位置への正確な対応付けは v1 では行わない（縦並び + ツールチップに帰属ラベルで近似）。
  // 表示トグルの状態は localStorage `eg_margin_marks:<courseId>`（精読モードと同型の
  // 許容例外）。既定は表示 ON。
  const MARGIN_MARKS_MAX = 12;
  // 第 23 波 F1: 印の母集合は GET .../cycle/margin-marks（サーバが登録簿の margin_marks
  // 宣言で決める）。以前は「問いの軌跡」の一覧を流用していたため、教材に付けた印
  // （気になる・まだ分からない…）が一度も出なかった。確定 tension の status 判定も
  // サーバ側（core/cycle/derive.py::build_margin_marks が TENSION_OWNED_STATUSES を読む）。
  let marginMarksCache = { courseId: "", marks: null };

  function marginMarksStorageKey(courseId) {
    return "eg_margin_marks:" + (courseId || state.courseId || "");
  }

  function isMarginMarksOn(courseId) {
    try {
      // キー未設定（null）は表示 ON（既定 ON）。明示的に "0" のときだけ OFF。
      return localStorage.getItem(marginMarksStorageKey(courseId)) !== "0";
    } catch (_) {
      return true;
    }
  }

  function setMarginMarksOn(on) {
    try {
      localStorage.setItem(marginMarksStorageKey(), on ? "1" : "0");
    } catch (_) { /* noop */ }
  }

  function extractMarginMarks(traces) {
    const marks = [];
    (traces || []).forEach(function (t) {
      if (!t || !t.text) return;
      // 「地図には反映しない」にした行は出さない（サーバでも落としている二重防御）。
      if (t.map_excluded) return;
      marks.push(t);
    });
    // サーバの並び（新しい順）をそのまま使い、上限で切る。
    return marks.slice(0, MARGIN_MARKS_MAX);
  }

  // 印を付けた・引っかかりや問いの帰属を確定した直後に、欄外の印を取り直す
  // （第 23 波 F1: 以前はコース切替までキャッシュを捨てなかった）。
  function refreshMarginMarks() {
    marginMarksCache = { courseId: "", marks: null };
    if (isMarginMarksOn()) loadMarginMarks();
    else renderMarginMarks();
  }

  // 印の図案（index.html のトグルボタン内 SVG と同じ形）: 段差でつまずく人。
  // 装飾のみなので innerHTML を使わず DOM API で組む（RD1: この描画系に innerHTML を持ち込まない）。
  const SVG_NS = "http://www.w3.org/2000/svg";
  function createStumbleIcon(size) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("width", String(size));
    svg.setAttribute("height", String(size));
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    svg.setAttribute("class", "stumble-icon");
    // 段差（手前の低い面 → 立ち上がり x=8.6 → 奥の高い面）と、進行方向（右）の
    // 段差につまずいて前のめりになる人（胴 → 腕 → 後脚 → 膝で折れる前脚）。
    // 前脚の足先（x≈6.7）は立ち上がりの手前に置き、線が重ならない隙間を残す
    // — 段に乗った絵・足が段に埋もれた絵にしない。頭は下で circle として足す。
    ["M0.8 13.9H8.6v-2.4h6.6", "M8.9 4.9 5.6 8.5M8.2 5.7 11.4 7.4M5.6 8.5 2.8 13.6M5.6 8.5 7.4 10.4 6.7 13.2"].forEach(function (d) {
      const path = document.createElementNS(SVG_NS, "path");
      path.setAttribute("d", d);
      path.setAttribute("fill", "none");
      path.setAttribute("stroke", "currentColor");
      path.setAttribute("stroke-width", "1.6");
      path.setAttribute("stroke-linecap", "round");
      path.setAttribute("stroke-linejoin", "round");
      svg.appendChild(path);
    });
    const head = document.createElementNS(SVG_NS, "circle");
    head.setAttribute("cx", "10.1");
    head.setAttribute("cy", "3.2");
    head.setAttribute("r", "1.9");
    head.setAttribute("fill", "currentColor");
    svg.appendChild(head);
    return svg;
  }

  function showMarginMarkTip(dot, text) {
    const tipEl = document.getElementById("margin-marks-tip");
    if (!tipEl) return;
    tipEl.textContent = text; // 本人の言葉の逐語のみ（RD1。textContent 描画で HTML 注入経路なし）
    const rect = dot.getBoundingClientRect();
    tipEl.style.top = rect.top + "px";
    tipEl.style.right = (window.innerWidth - rect.left + 6) + "px";
    tipEl.hidden = false;
  }

  function hideMarginMarkTip() {
    const tipEl = document.getElementById("margin-marks-tip");
    if (tipEl) tipEl.hidden = true;
  }

  function renderMarginMarks() {
    const layer = document.getElementById("margin-marks");
    const toggle = document.getElementById("margin-marks-toggle");
    if (!layer) return;
    const hasCourse = !!(state.course && state.courseId);
    if (toggle) {
      toggle.hidden = !hasCourse;
      toggle.setAttribute("aria-pressed", isMarginMarksOn() ? "true" : "false");
    }
    layer.textContent = "";
    const marks = (marginMarksCache.courseId === state.courseId && marginMarksCache.marks) || [];
    if (!hasCourse || !isMarginMarksOn() || marks.length === 0) {
      layer.hidden = true;
      return;
    }
    marks.forEach(function (t) {
      const dot = document.createElement("button");
      dot.type = "button";
      dot.className = "margin-mark-dot" +
        (t.kind === "tension" ? " tension" : "") + (t.kind === "anchor_mark" ? " mark" : "");
      dot.appendChild(createStumbleIcon(13));
      // ツールチップは本人の言葉の逐語 + 印の種類・帰属ラベル（textContent のみ・数値なし）。
      const anchorLabel = t.anchor_label || "";
      const markLabel = t.mark_label || "";
      const tip = (markLabel ? "「" + markLabel + "」 " : "") +
        (anchorLabel ? "〔" + anchorLabel + "〕 " : "") + (t.text || "");
      dot.addEventListener("mouseenter", function () { showMarginMarkTip(dot, tip); });
      dot.addEventListener("focus", function () { showMarginMarkTip(dot, tip); });
      dot.addEventListener("mouseleave", hideMarginMarkTip);
      dot.addEventListener("blur", hideMarginMarkTip);
      dot.addEventListener("click", function () { showMarginMarkTip(dot, tip); }); // タップ端末向け
      layer.appendChild(dot);
    });
    layer.hidden = false;
  }

  async function loadMarginMarks() {
    const cid = state.courseId;
    if (!cid) return;
    if (marginMarksCache.courseId === cid && marginMarksCache.marks) {
      renderMarginMarks();
      return;
    }
    let data = null;
    try {
      const res = await apiFetch("/learning/courses/" + cid + "/cycle/margin-marks");
      if (res.ok) data = await res.json();
    } catch (_) {
      data = null;
    }
    if (state.courseId !== cid) return; // コース切替後の遅延応答を破棄
    if (!data || !Array.isArray(data.marks)) {
      renderMarginMarks(); // fail-closed: 取れなければ何も出さない（キャッシュは残さない）
      return;
    }
    marginMarksCache = { courseId: cid, marks: extractMarginMarks(data.marks) };
    renderMarginMarks();
  }

  function initMarginMarks() {
    const toggle = document.getElementById("margin-marks-toggle");
    if (!toggle) return;
    toggle.addEventListener("click", function () {
      const next = !isMarginMarksOn();
      setMarginMarksOn(next);
      hideMarginMarkTip();
      if (next && !(marginMarksCache.courseId === state.courseId && marginMarksCache.marks)) {
        loadMarginMarks(); // ON にした時点で未取得ならここで1回だけ取得する
      } else {
        renderMarginMarks();
      }
    });
  }

  // 鏡面化（seminar_brief_mirroring_design.md §2, EX-3b 裁定）: 学習者の解釈表明・詰まりへの
  // 「言い直し」部分。サーバが 〔鏡〕マーカーから決定論抽出した LearningChatResponse.mirror
  // （optional）のみを描画する（フロント regex での再抽出はしない — §3 精査①）。
  // EX-3b⑤: AI 由来であることを本人発話と視覚区別する（.mirror-block + ラベル）。
  // 訂正チップ（[そのとおり] [少し違う]）は入力欄への文言プリフィルのみで API は呼ばない —
  // 送信は本人の通常発話として既存の tension/anchor digest の弁に流れる（§3 精査⑤）。
  // 鏡文を localStorage へ保存したり、鏡文そのものを再送信したりしない（窓の外へ持ち出さない）。
  function renderMirrorBlock(msg) {
    if (!msg || !msg.mirror || !msg.mirror.text) return "";
    var html = '<div class="mirror-block">';
    html += '<div class="mirror-label">AIによる言い直し</div>';
    html += '<div class="mirror-text">' + escHtml(msg.mirror.text) + '</div>';
    html += '<div class="mirror-chips">';
    html += '<button class="lx-ghost mirror-chip" data-mirror-prefill="そのとおりです。">そのとおり</button>';
    html += '<button class="lx-ghost mirror-chip" data-mirror-prefill="少し違います。">少し違う</button>';
    html += '</div></div>';
    return html;
  }

  // 入口統合 Phase 1（learning_chat_entry_unification_design.md §6, LC6/LC7）:
  // 「どの様相（会話の調子）で答えたか」の 1 行。サーバが当該発話から**推定**した
  // ときだけ出す事実であって、督促でも評価でもない。
  //   - source === "explicit"（本人が選んだ）→ 何も出さない
  //   - stance === "tutor"（現行の既定）    → 何も出さない（既定は無表示＝静音）
  // 表示ラベルはサーバ（core/label_vocab.py の LEARNING_STANCE_LABELS）が付けた
  // stance.label をそのまま描く — フロントに様相→日本語の表を持たない（ミラー規律）。
  // confidence・一致度などの数値は DTO に無く、ここでも一切描かない（LC7）。
  // IK-0545: 回答本文の逐語引用が出典本文と一致を確認できなかった出典ごとに 1 行。
  // 文言はサーバ（core/citation_check.py の CITATION_UNMATCHED_NOTE）が返す note を素通しする
  // （フロントに文言を焼き込まない）。[出典N] は後段の linkifyCitations で出典チップになる。
  function renderCitationCheckLine(msg) {
    var check = msg && msg.citation_check;
    var items = (check && Array.isArray(check.unmatched)) ? check.unmatched : [];
    if (!items.length) return "";
    var html = "";
    items.forEach(function (item) {
      if (!item || !item.citation || !item.note) return;
      html += '<div class="citation-check-line" data-citation-check="' + escHtml(String(item.citation)) + '">' +
        '[出典' + escHtml(String(item.citation)) + ']<span class="citation-check-fact">' +
        escHtml(item.note) + '</span></div>';
    });
    return html;
  }

  function renderStanceLine(msg) {
    var st = msg && msg.stance;
    if (!st || st.source !== "inferred" || !st.stance || st.stance === "tutor") return "";
    // discuss 中はサーバ側が推定に入らない（LC1/§4.5）。念のための二重ガード。
    if (isDiscussMode()) return "";
    var html = '<div class="stance-line" data-ui-anchor="chat.stance-chip">';
    html += '<span class="stance-fact">' + escHtml(st.label || "") + '答えました。</span>';
    // 訂正は 1 タップで、その 1 往復にだけ効く（sticky にしない, §6）。
    if (msg.reply_to_id) {
      html += '<button type="button" class="lx-ghost secondary stance-correct-btn"' +
        ' data-stance-correct="tutor"' +
        ' data-reply-to="' + escHtml(msg.reply_to_id) + '">ふつうの質問として聞き直す</button>';
    }
    html += '</div>';
    return html;
  }

  // 様相の訂正: 新しいエンドポイントは作らず、元の問いを**明示**の typed action
  // （ask_question = DOMAIN_RAG 確定）で同じ位置から再処理する（§5 / 既存の書き直し経路
  // replace_message_id → truncate_chat_and_supersede。旧往復の派生痕跡は supersede で残る）。
  function correctStance(replyToId, stance) {
    if (state.sending || !replyToId) return;
    var idx = _findMessageIndexById(replyToId);
    if (idx === -1 || state.chatMessages[idx].role !== "user") return;
    var text = state.chatMessages[idx].content || "";
    if (!text) return;
    // 書き直し中の状態が残っていると二重に差し替えてしまうため、先に解除する。
    if (state.editingMessageId) cancelEditMessage();
    sendDiscussMetric("stance_corrected", { stance: stance || "tutor" });
    sendMessage(text, {
      intent_mode: Session.inDetour() ? "explore" : "on_path",
      support_action: "ask_question",
      _replace_message_id: replyToId,
    });
  }

  // 構造帰属（方法C）: 回答末尾の1タップ確認プロンプト。ゲート済み応答にのみ付く。
  // 選択しないまま流しても問い自体は unclassified で保持される（P4/P7）。
  function renderAnchorConfirmPrompt(msg) {
    var ac = msg.anchor_confirm;
    if (!ac || ac.done || !ac.trace_id) return "";
    var tid = escHtml(ac.trace_id);
    var html = '<div class="anchor-confirm" style="margin-top:10px;padding-top:8px;border-top:1px dashed var(--color-border,#ccc);font-size:12px">';
    html += '<div style="opacity:.8;margin-bottom:6px">この疑問はどれに近いですか？（任意・1タップ）</div>';
    html += '<div style="display:flex;flex-wrap:wrap;gap:6px">';
    (ac.options || ANCHOR_DOUBT_OPTIONS).forEach(function (o) {
      html += '<button class="lx-ghost" data-anchor-prompt-trace="' + tid +
        '" data-anchor-prompt-doubt="' + escHtml(o.doubt_type) + '">' + escHtml(o.label) + '</button>';
    });
    html += '<button class="lx-ghost secondary" data-anchor-prompt-trace="' + tid +
      '" data-anchor-prompt-doubt="">スキップ</button>';
    html += '</div></div>';
    return html;
  }

  // 方法C のプロンプトを消化済みにする（再描画で出さない）。
  function markAnchorPromptDone(traceId) {
    state.chatMessages.forEach(function (m) {
      if (m.anchor_confirm && m.anchor_confirm.trace_id === traceId) {
        m.anchor_confirm.done = true;
      }
    });
  }

  // 教材区画ヘッダ（②提示形式, §3.2）: 左=「教材 · トピック名」/ 右=セグメント
  // [📖 読む|🎙 講義]。discuss モード中や無選択時はセグメントごと隠す（教材区画が
  // プレースホルダに変わる／表示対象が無いため）。renderMaterialRegion から毎回呼ぶ。
  function updateMaterialHeader() {
    var titleEl = document.getElementById("material-header-title");
    if (titleEl) {
      var topic = getCurrentTopic();
      var label = "教材";
      if (isDiscussMode()) {
        label = "論文の要点";
      } else if (topic && topic.title) {
        label = "教材 · " + topic.title;
      }
      titleEl.textContent = label;
    }
    var toggle = document.getElementById("material-format-toggle");
    if (toggle) toggle.hidden = isDiscussMode() || !state.currentTopicId;
  }

  // 教材区画（本筋・順路）: 教材本文を独立スクロール領域に描画する。
  // ここは renderChat とは別の #material-body に出すため、会話で流れて消えない。
  function renderMaterialRegion() {
    var body = document.getElementById("material-body");
    if (!body) return;
    updateMaterialHeader();
    // 理解サイクル Phase 1（ANCHOR, §5.4）: 常設ストリップの表示・非表示はどの分岐
    // （discuss/読込中/通常）でも同じ条件で決まるため、早期 return の前で一度だけ判定する。
    updateQuickAnchorStrip();
    // discuss.js の stillInDiscussContext() が「非同期の開幕画面フェッチが戻った時点でも
    // まだ discuss モードのままか」を判定するための不可視の合図（旧 #material-here の
    // textContent="論文と議論中" を置き換え。表示テキストではなく data 属性にする）。
    body.dataset.discussActive = isDiscussMode() ? "true" : "false";
    if (!state.course || !state.currentTopicId) {
      body.innerHTML = '<div style="color:var(--color-text-tertiary);font-size:13px">トピックを選択すると教材が表示されます。</div>';
      updateNextTopicBtn();
      return;
    }
    // discuss モード（論文と話す）: 存在しない予約トピックのため教材チャンクは無い。
    // まず Phase 1 の素直なプレースホルダを描画し（fail-closed の既定表示）、
    // discuss.js（Phase 2）が開幕画面（中心命題・バックボーン・最初の一手）を
    // 取得できた場合のみここを置き換える。取得できない/該当なしなら
    // プレースホルダのまま（フィクスチャ・偽データは出さない）。
    if (isDiscussMode()) {
      body.innerHTML = renderDiscussPlaceholder();
      if (window.Discuss) window.Discuss.renderOpening(body, state.courseId);
      updateNextTopicBtn();
      return;
    }
    // IK-0947: 教材が空と分かった（読み込み済みで区画ゼロ）ときは、読み込み中と言わず
    // サーバの事実文（preparation_notice）をそのまま出す。
    if (state.topicMaterial && state.topicMaterial.length === 0 && state.topicMaterialNotice) {
      body.innerHTML = '<div class="material-block-header">教材</div>' +
        '<div class="material-notice material-notice--empty" role="note">' + escHtml(state.topicMaterialNotice) + '</div>';
      updateNextTopicBtn();
      return;
    }
    if (!state.topicMaterial || state.topicMaterial.length === 0) {
      body.innerHTML = '<div style="color:var(--color-text-tertiary);font-size:13px">教材を読み込み中…</div>';
      updateNextTopicBtn();
      return;
    }
    var html = '<div class="material-block-header">教材</div>';
    // IK-0375: 教材が準備中・未生成で PDF 由来チャンクを出しているときの事実文1行。
    // 警告色にしない・操作要素ではないので data-ui-anchor を付けない。null なら描かない。
    if (state.topicMaterialNotice) {
      html += '<div class="material-notice" role="note">' + escHtml(state.topicMaterialNotice) + '</div>';
    }
    state.topicMaterial.forEach(function (chunk, segmentIndex) {
      // Phase 3（ホバー+ラッチ, §7）: ラダー4位「直近回答の第1根拠チャンク」と同じ
      // chunk_id 系だが、ここではラッチ時に「どのチャンク内で注目したか」を拾うための
      // data 属性。既存の描画には影響しない（純粋な追加属性）。
      // data-segment-index は学ぶ単位 P2-7（設計 §8）: 選択範囲がどの教材区画に属するかを
      // DOM から決定論的に取るための担体。サーバ側の区画番号解決
      // （resolve_selection_segment）と同じ単位（配信された教材区画の表示順）。
      html += '<div class="material-chunk" data-chunk-id="' + escHtml(chunk.id || "") + '"'
        + ' data-segment-index="' + segmentIndex + '">';
      if (chunk.chapter || chunk.section) {
        var loc = [chunk.chapter, chunk.section].filter(Boolean).join(" › ");
        html += '<div class="material-chunk-loc">' + escHtml(loc) + '</div>';
      }
      html += '<div class="material-chunk-text">' + renderMaterialChunk(chunk) + '</div>';
      if (chunk.graph_mentions && chunk.graph_mentions.length > 0) {
        html += '<div class="graph-suggestions">';
        chunk.graph_mentions.slice(0, 4).forEach(function (m) {
          var label = m.label || m.surface_text || m.element_id || "この要素";
          var actionText = (m.element_type === "citation") ? "引用情報" :
            (m.element_type === "reference") ? "参照先" : "説明";
          html += '<button class="graph-suggest-btn"'
            + ' data-chunk-id="' + escHtml(chunk.id || "") + '"'
            + ' data-element-id="' + escHtml(m.element_id || "") + '"'
            + ' data-element-type="' + escHtml(m.element_type || "concept") + '"'
            + ' data-element-label="' + escHtml(label) + '"'
            + ' title="' + escHtml(label) + '">';
          html += escHtml(label + "の" + actionText) + '</button>';
        });
        html += '</div>';
      }
      html += '</div>';
    });
    body.innerHTML = html;
    hydrateMaterialFigures(body);

    // グラフサジェストの配線（教材区画内）
    body.querySelectorAll(".graph-suggest-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var label = this.getAttribute("data-element-label") ||
          this.textContent.replace(/\s*の(?:説明|引用情報|参照先)$/, "");
        var type = this.getAttribute("data-element-type") || "concept";
        // 要素が理論コンポーネントの場合は、標準/各教員の説明バージョンを表示する(C層 Phase 2)。
        if (type === "component") {
          showComponentExplanations(this, this.getAttribute("data-element-id") || "", label);
          return;
        }
        var payload = {
          action: "EXPLAIN_GRAPH_ELEMENT",
          chunk_id: this.getAttribute("data-chunk-id") || "",
          element_id: this.getAttribute("data-element-id") || "",
          element_type: type,
          element_label: label,
        };
        Object.assign(payload, Session.contextPayload());
        var suffix = type === "citation" ? "の引用情報" : type === "reference" ? "の参照先" : "を説明";
        sendMessage(label + suffix, payload);
      });
    });
    updateNextTopicBtn();
  }

  // チャット区画のモードバー（§3.4 静音化）: discuss（論文と議論中）と寄り道のときだけ表示する。
  // 通常状態（本筋・on-path）はバー自体を出さない — バーの出現自体が「特殊状態」の意味を持つ。
  function renderModeBar() {
    var bar = document.getElementById("mode-bar");
    if (!bar) return;
    if (!state.course || !state.currentTopicId) { bar.hidden = true; return; }
    // レクチャー外科手術 案①（§15）: 質問のため講義を一時停止中は、他の状態表示より
    // 優先して再開導線を出す（旧 lecture-chat-popup の再開ボタンをモードバーへ統合）。
    if (typeof lectureState !== "undefined" && lectureState.active && lectureState.pausedForQuestion) {
      bar.hidden = false;
      bar.className = "mode-bar lecture-paused";
      bar.innerHTML = '<span class="mb-label">🎙 講義を一時停止中</span>' +
        '<button class="mb-resume" data-mode-resume-lecture>▶ 再開</button>';
      var resumeBtn = bar.querySelector("[data-mode-resume-lecture]");
      if (resumeBtn) resumeBtn.addEventListener("click", resumeLecture);
      return;
    }
    // discuss モード（論文と話す）: 復帰督促・寄り道の語彙を使わない中立表示。
    if (isDiscussMode()) {
      bar.hidden = false;
      bar.className = "mode-bar discuss";
      bar.innerHTML = '<span class="mb-label">🗣 論文と議論中</span>';
      return;
    }
    if (Session.inDetour()) {
      bar.hidden = false;
      var origin = Session.detourOrigin() || {};
      var label = (state.learningSupport && (state.learningSupport.detour_label || state.learningSupport.status_label)) || "寄り道中";
      if (label.length > 28) label = label.slice(0, 28) + "…";
      bar.className = "mode-bar detour";
      bar.innerHTML =
        '<span class="mb-label">🔍 寄り道中：' + escHtml(label) +
        '<span class="mb-sub"> ／ 本筋〈' + escHtml(origin.topic_title || "") + '〉に戻れます</span></span>' +
        '<button class="mb-return" data-mode-return="' + escHtml(origin.topic_id || "") + '">↩ 本筋へ戻る</button>';
      var rbtn = bar.querySelector("[data-mode-return]");
      if (rbtn) rbtn.addEventListener("click", function () {
        returnToLearningPath(this.getAttribute("data-mode-return"));
      });
    } else {
      // on-path（通常状態）: モードバーを非表示にする。情報は教材フッタの
      // 「確認して次へ」のみが担い、常設の「本筋：〜」表示は持たない。
      bar.hidden = true;
      bar.className = "mode-bar on-path";
      bar.innerHTML = "";
    }
  }

  // 既にHTMLエスケープ済みのテキストを行単位で走査し、見出し・箇条書き・
  // 番号付きリスト・段落へ変換する。inline はボールド/コード変換コールバック。
  // headingBase: 見出しレベルのシフト量（0=素の #→h1。教材本文は 1 を渡し #→h2 とし、
  // ページ見出し h1 と衝突させない）。レベルは h6 で頭打ち。
  function mdBlocksToHtml(escaped, inline, headingBase) {
    var lines = escaped.split("\n");
    var out = [];
    var listType = null; // "ul" | "ol"
    var para = [];
    var base = headingBase || 0;
    function closeList() { if (listType) { out.push("</" + listType + ">"); listType = null; } }
    function flushPara() {
      if (para.length) { out.push("<p>" + para.join("<br>") + "</p>"); para = []; }
    }
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i].replace(/\s+$/, "");
      if (line === "") { flushPara(); closeList(); continue; }
      var h = /^(#{1,6})\s+(.*)$/.exec(line);
      if (h) {
        flushPara(); closeList();
        var lvl = Math.min(6, h[1].length + base);
        out.push("<h" + lvl + ">" + inline(h[2]) + "</h" + lvl + ">");
        continue;
      }
      var ul = /^\s*[-*+]\s+(.*)$/.exec(line);
      if (ul) {
        flushPara();
        if (listType !== "ul") { closeList(); out.push("<ul>"); listType = "ul"; }
        out.push("<li>" + inline(ul[1]) + "</li>");
        continue;
      }
      var ol = /^\s*(\d+)[.)]\s+(.*)$/.exec(line);
      if (ol) {
        flushPara();
        // 連続しない番号付き項目（各 "2." "3." が段落で分断される節見出しなど）でも
        // 元の番号を保つため、リスト開始時に start 属性へ実番号を反映する。
        if (listType !== "ol") {
          closeList();
          var start = parseInt(ol[1], 10);
          out.push(start > 1 ? '<ol start="' + start + '">' : "<ol>");
          listType = "ol";
        }
        out.push("<li>" + inline(ol[2]) + "</li>");
        continue;
      }
      closeList();
      para.push(inline(line));
    }
    flushPara(); closeList();
    return out.join("");
  }

  // 応答の骨格（RS3）: msg.shape.closing_question が本文の末尾にあれば切り分ける。
  // 見つからない（本文が組み替えられた・履歴復元で shape が無い）ときは本文をそのまま返す。
  function splitClosingQuestion(msg, text) {
    var content = text || "";
    var q = msg && msg.shape && msg.shape.closing_question;
    if (!q) return { body: content, question: "" };
    var trimmed = content.replace(/\s+$/, "");
    if (trimmed.slice(-q.length) !== q) return { body: content, question: "" };
    var body = trimmed.slice(0, trimmed.length - q.length).replace(/\s+$/, "");
    if (!body) return { body: content, question: "" };
    return { body: body, question: q };
  }

  function renderAiContent(text, msg) {
    // 応答の骨格（dialogue_response_shape_design.md RS3）: サーバが残した末尾の問い返し
    // 1 つ（msg.shape.closing_question）を本文から分け、独立した最後の段落として描く
    // （本文と二重に出さない）。問い返し自体は shape を持たない msg で描く（再帰で分けない・出典チップは生かす）。
    var closingHtml = "";
    var shaped = splitClosingQuestion(msg, text);
    if (shaped.question) {
      text = shaped.body;
      closingHtml = '<div class="closing-question">' + renderAiContent(shaped.question, { sources: (msg && msg.sources) || [] }) + "</div>";
    }
    // Preserve LaTeX expressions before HTML escaping（正本は preserveLatexBlocks — IK-1255）
    var preservedLatex = preserveLatexBlocks(text);
    var latexBlocks = preservedLatex.blocks;
    var preserved = preservedLatex.text;

    // Click targets are delivered exclusively via the structured `next_actions`
    // contract (normalized server-side). Here we only strip leftover inline
    // markers from legacy stored messages so they never leak as visible text or
    // the old \x00SUGGEST_n\x00 sentinels.
    preserved = preserved
      .replace(/\[ACTION_BUTTON:\s*[^\]\n]{1,120}\]/g, "")
      .replace(/\[[^\]\n]{2,80}?について(?:詳しく)?(?:聞く|教えて|教えてください|知りたい)\]/g, "")
      .replace(/(?:^|\n)(?:\d+[.．]\s*)?【ネクストアクション】[\s\S]*$/m, "")
      // 鏡面化（seminar_brief_mirroring_design.md §3 精査①）: 履歴に残ったレガシーの
      // 〔鏡〕マーカーを剥がす（可視テキストとして漏らさない）。鏡ブロックの再構成は
      // しない＝本文としてそのまま読める（許容劣化）。
      .replace(/〔\/?鏡〕/g, "")
      .replace(/[ \t]+\n/g, "\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim();

    // Escape HTML
    var html = escHtml(preserved);
    // Block-level markdown: headings (#..######), ordered/unordered lists,
    // and paragraphs. Operates on already-escaped text so markers survive.
    html = mdBlocksToHtml(html, inlineMarkdown);

    // Restore LaTeX blocks
    html = restoreLatexBlocks(html, latexBlocks);

    // Render next-step buttons — single source: the structured next_actions
    // contract. Each button carries a typed support-action + an explicit
    // message, so clicking never round-trips a display label through intent
    // classification.
    if (msg && msg.next_actions && msg.next_actions.length > 0) {
      html += renderNextActions(msg.next_actions);
    }

    // 分野の地図 (Issue C-3): 学習パス提案カード (§8)
    if (msg && msg.atlas_path_card) {
      html += renderAtlasPathCard(msg.atlas_path_card);
    }

    // discuss モード（論文と話す）Phase 2: 分岐チップ（深掘り／横展開）。
    // アシスタント応答の直後にのみ出す（discuss モード限定・設計 §3.4）。
    // 開幕の立場質問を置いただけのターン（discuss_prompt）には出さない — 学習者に
    // 求めているのは立場の表明なので、深掘り／横展開へ逃がす導線を並べない。
    // 論文の海の document 直付け議論（surface="document"）は会話欄が別なので出さない。
    var docSurface = !!(msg && msg.surface === "document");
    if (isDiscussMode() && !docSurface && window.Discuss && !(msg && msg.discuss_prompt)) {
      html += window.Discuss.renderBranchChips();
    }

    // 回答内容の出所（教材/別の資料/モデル生成）と L1 信頼性（tier）を末尾に明示する。
    if (msg && (msg.content_grounding || msg.overall_tier)) {
      var bar = '<div class="answer-tier-bar">';
      if (msg.content_grounding) bar += groundingBadge(msg.content_grounding);
      if (msg.overall_tier) {
        bar += '<span class="answer-tier-label">この回答の根拠の格</span>';
        bar += tierBadge(msg.overall_tier);
      }
      if (msg.mock) bar += mockFlag("この回答に mock データが含まれます");
      bar += "</div>";
      html += bar;
    }

    // 入口統合 Phase 1（§6）: 様相チップ（推定で答えたときだけの 1 行 + 訂正）。
    // 出所（tier / grounding）の直後に置く — 根拠の提示は様相にかかわらず同じ。
    html += renderStanceLine(msg);

    // IK-0545: 逐語引用と出典本文の一致検査（サーバの事実文をそのまま描く。警告色にしない）。
    html += renderCitationCheckLine(msg);

    // ヘルプルート（§1-3-6）: マニュアル出典。HELP 応答時のみ非 null。
    // chunk ではないためクリック動作は持たせない（/source-chunk/ には接続しない）。
    if (msg && msg.manual_citations && msg.manual_citations.length > 0) {
      html += '<div class="manual-citation-line">' +
        msg.manual_citations.map(function (c) {
          return '<span class="manual-citation-chip">📖 マニュアル: ' + escHtml((c && c.title) || (c && c.file) || "") + '</span>';
        }).join("") +
        '</div>';
    }

    // 本文中の連番出典 [出典N] を、該当チャンクをポップアップ表示できる span に変換する。
    return linkifyCitations(html, msg) + closingHtml;
  }

  // ── 学習画面の文章レンダラ（数式・強調）の正本（IK-1255）────────────────────────
  // 学習チャットの応答・論文の海の議論（corpus-sea.js）・discuss 開幕画面（discuss.js）が
  // 同じ規則で $…$ / $$…$$ / \(…\) / \[…\] と **強調** を描く。画面ごとに描画を
  // 書き写さない（書き写すと片方だけ生の LaTeX が残る — 論文の海で起きた）。
  function preserveLatexBlocks(text) {
    var blocks = [];
    var out = String(text || "");
    function keep(display) {
      return function (m, expr) {
        var idx = blocks.length;
        blocks.push({ display: display, expr: expr });
        return "\x00LATEX_BLOCK_" + idx + "\x00";
      };
    }
    out = out.replace(/\$\$([\s\S]+?)\$\$/g, keep(true));
    out = out.replace(/\\\[([\s\S]+?)\\\]/g, keep(true));
    out = out.replace(/\\\(([\s\S]+?)\\\)/g, keep(false));
    out = out.replace(/\$([^\$\n]+?)\$/g, keep(false));
    return { text: out, blocks: blocks };
  }

  function restoreLatexBlocks(html, blocks) {
    return html.replace(/\x00LATEX_BLOCK_(\d+)\x00/g, function (_, idx) {
      var block = blocks[parseInt(idx)];
      try {
        return window.katex && window.EGMath
          ? window.EGMath.renderToString(normalizeKatexFormula(block.expr, block.display), { displayMode: block.display, throwOnError: false })
          : (block.display ? "$$" + escHtml(block.expr) + "$$" : "$" + escHtml(block.expr) + "$");
      } catch (e) {
        return block.display ? "$$" + escHtml(block.expr) + "$$" : "$" + escHtml(block.expr) + "$";
      }
    });
  }

  // Inline formatting: bold / inline code（エスケープ済みの文字列に掛ける）。
  function inlineMarkdown(s) {
    s = s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    return s;
  }

  // 1 行ぶんの文（ラベル・チップ・短い本文）を数式と強調つきで描く。段落は作らない。
  function renderInlineRich(text) {
    var p = preserveLatexBlocks(text);
    return restoreLatexBlocks(inlineMarkdown(escHtml(p.text)), p.blocks);
  }

  var RICH_TEXT_PATTERN = /\$|\\\(|\\\[|\*\*/;
  var RICH_TEXT_SKIP_TAGS = { SCRIPT: 1, STYLE: 1, TEXTAREA: 1, INPUT: 1, CODE: 1, PRE: 1, SVG: 1 };

  // 既に描いた区画（innerHTML 済み）の中の文字ノードを、上と同じ規則で描き直す。
  // 開幕画面のように esc() で組み立てた HTML に後から掛けるための口。属性値（送信する問い
  // など）は触らない。KaTeX 描画済みの中には入らない（二重に描かない）。
  function typesetRichText(rootEl) {
    if (!rootEl || !document.createTreeWalker) return;
    var walker = document.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT, {
      acceptNode: function (node) {
        if (!node.nodeValue || !RICH_TEXT_PATTERN.test(node.nodeValue)) return NodeFilter.FILTER_REJECT;
        for (var el = node.parentNode; el && el !== rootEl.parentNode; el = el.parentNode) {
          if (el.nodeType !== 1) continue;
          if (RICH_TEXT_SKIP_TAGS[String(el.tagName || "").toUpperCase()]) return NodeFilter.FILTER_REJECT;
          if (el.classList && (el.classList.contains("katex") || el.classList.contains("rich-inline"))) {
            return NodeFilter.FILTER_REJECT;
          }
        }
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    var targets = [];
    while (walker.nextNode()) targets.push(walker.currentNode);
    targets.forEach(function (node) {
      var html = renderInlineRich(node.nodeValue);
      if (html === escHtml(node.nodeValue)) return;
      var span = document.createElement("span");
      span.className = "rich-inline";
      span.innerHTML = html;
      node.parentNode.replaceChild(span, node);
    });
  }

  window.LearnRender = {
    renderAiContent: function (text, msg) { return renderAiContent(text, msg); },
    renderInline: renderInlineRich,
    typeset: typesetRichText,
  };

  // [出典N] → クリック可能な出典チップ（対応する根拠が無ければそのまま素通し）。
  function linkifyCitations(html, msg) {
    var byIndex = {};
    ((msg && msg.sources) || []).forEach(function (s) {
      if (s && s.index) byIndex[s.index] = s;
    });
    return html.replace(/\[出典(\d+)\]/g, function (m, n) {
      var s = byIndex[parseInt(n, 10)];
      if (!s || !s.chunk_id) return m;
      return '<span class="src-cite" role="button" tabindex="0"'
        + ' data-chunk-id="' + escHtml(s.chunk_id) + '"'
        + ' data-tier="' + escHtml(s.tier || "") + '"'
        + ' data-title="' + escHtml(s.source_title || "") + '">'
        + escHtml(m) + '</span>';
    });
  }

  // ── 出典ポップアップ ────────────────────────────────────────────────
  function _srcOutsideClose(e) {
    var pop = document.getElementById("src-popup");
    if (!pop) return;
    if (pop.contains(e.target) || (e.target.classList && e.target.classList.contains("src-cite"))) return;
    closeSourcePopup();
  }

  function closeSourcePopup() {
    var p = document.getElementById("src-popup");
    if (p) p.remove();
    document.removeEventListener("mousedown", _srcOutsideClose, true);
    document.removeEventListener("keydown", _srcEscClose, true);
  }

  function _srcEscClose(e) { if (e.key === "Escape") closeSourcePopup(); }

  function _positionSourcePopup(pop, anchor) {
    var r = anchor.getBoundingClientRect();
    var pw = Math.min(420, window.innerWidth - 24);
    pop.style.width = pw + "px";
    var left = Math.max(12, Math.min(r.left, window.innerWidth - pw - 12));
    var top = r.bottom + 8;
    // 下に入りきらなければ上に出す。
    if (top + 280 > window.innerHeight && r.top > window.innerHeight - r.bottom) {
      pop.style.bottom = (window.innerHeight - r.top + 8) + "px";
      pop.style.top = "auto";
    } else {
      pop.style.top = top + "px";
    }
    pop.style.left = left + "px";
  }

  async function openSourcePopup(anchor) {
    closeSourcePopup();
    var chunkId = anchor.getAttribute("data-chunk-id");
    if (!chunkId || !state.courseId) return;
    var tier = anchor.getAttribute("data-tier") || "";
    var title = anchor.getAttribute("data-title") || "";

    var pop = document.createElement("div");
    pop.className = "src-popup";
    pop.id = "src-popup";
    var head = '<div class="src-popup-head">' +
      '<span class="src-popup-title">' + escHtml(title) + '</span>' +
      tierBadge(tier) +
      // 類似度（cosine）の生値は学習者に見せない（数値非表示の原則。VA2 と同じ）。
      '<button class="src-popup-close" aria-label="閉じる">×</button></div>';
    pop.innerHTML = head + '<div class="src-popup-body">読み込み中…</div>';
    document.body.appendChild(pop);
    _positionSourcePopup(pop, anchor);
    pop.querySelector(".src-popup-close").addEventListener("click", closeSourcePopup);
    document.addEventListener("mousedown", _srcOutsideClose, true);
    document.addEventListener("keydown", _srcEscClose, true);

    try {
      var res = await apiFetch("/learning/courses/" + state.courseId + "/source-chunk/" + encodeURIComponent(chunkId));
      var body = pop.querySelector(".src-popup-body");
      if (!body) return;
      if (res.ok) {
        var data = await res.json();
        var inner = "";
        if (data.section) inner += '<div class="src-popup-section">' + escHtml(data.section) + '</div>';
        // renderMaterialChunk は [[FORMULA_N]] / [[FIGURE_N]] を解決した自己完結 HTML を返す。
        inner += '<div class="material-chunk-text">' +
          renderMaterialChunk({ text: data.text, formulas: data.formulas, figures: data.figures }) + '</div>';
        body.innerHTML = inner;
        hydrateMaterialFigures(body);
      } else if (res.status === 404) {
        // 履歴に焼き込まれた古い出典は、教材の再解析・削除でチャンクが消えていることがある
        // （履歴復元でチップが出る以上、この経路は通常運用で起こりうる）。事実だけ返す。
        body.textContent = "この出典は現在参照できません（教材が更新または削除された可能性があります）。";
      } else {
        body.textContent = "出典を取得できませんでした。";
      }
    } catch (_) {
      var b = pop.querySelector(".src-popup-body");
      if (b) b.textContent = "サーバーに接続できません。";
    }
  }

  // ── 説明バージョン ポップアップ(C層 Phase 2) ───────────────────────────
  // 1つの理論・概念に対する「標準の説明」と「各教員の説明」を並べて表示する。
  // 承認済み(teacher_approved)のみ。承認の厚みは段階ラベルで示し、点数は出さない。
  async function showComponentExplanations(anchor, componentId, label) {
    closeSourcePopup();
    if (!componentId || !state.courseId) return;
    const pop = document.createElement("div");
    pop.className = "src-popup";
    pop.id = "src-popup";
    pop.innerHTML = '<div class="src-popup-head">' +
      '<span class="src-popup-title">' + escHtml(label || "説明バージョン") + '</span>' +
      '<button class="src-popup-close" aria-label="閉じる">×</button></div>' +
      '<div class="src-popup-body">読み込み中…</div>';
    document.body.appendChild(pop);
    _positionSourcePopup(pop, anchor);
    pop.querySelector(".src-popup-close").addEventListener("click", closeSourcePopup);
    document.addEventListener("mousedown", _srcOutsideClose, true);
    document.addEventListener("keydown", _srcEscClose, true);
    try {
      const res = await apiFetch("/learning/courses/" + state.courseId +
        "/components/" + encodeURIComponent(componentId) + "/explanations" +
        // IK-0892: 部品の文脈と同じ焦点論文を添える（comp_001 は論文をまたいで衝突する）。
        focusQuerySuffix("?"));
      const body = pop.querySelector(".src-popup-body");
      if (!body) return;
      if (!res.ok) {
        // IK-0861: 404（このコースの教材に無い部品）は取得失敗と分け、サーバの事実文を描く。
        var failText = "説明を取得できませんでした。";
        if (res.status === 404) {
          try {
            const err = await res.json();
            if (err && typeof err.detail === "string" && err.detail && err.detail !== "Course not found") {
              failText = err.detail;
            }
          } catch (_) { /* 既定の文 */ }
        }
        body.textContent = failText;
        return;
      }
      const data = await res.json();
      // 第 7 波（IK-1021 doubt 側）: 凍結時の部品が置き換わり後継が決まらないときは、見出しに
      // 凍結時の部品名・本文にサーバの事実文だけ（別の部品の検証状態の一行は添えない）。
      if (data && data.available === false) {
        var expTitle = pop.querySelector(".src-popup-title");
        if (expTitle && data.frozen_label) expTitle.textContent = data.frozen_label;
        body.textContent = data.frozen_label_line || data.note || "説明を取得できませんでした。";
        body.setAttribute("data-component-superseded", "1");
        return;
      }
      const items = (data && data.explanations) || [];
      if (!items.length) {
        body.textContent = (data && data.note) || "承認済みの説明はまだありません。";
        // IK-0906: 説明が無くても検証状態の一行は出す（別の軸の情報を同じ空で消さない）。
        appendLearnerLedgerLine(body, "component", componentId);
        return;
      }
      body.innerHTML = items.map(function (e) {
        const who = e.kind === "standard" ? "標準の説明" : ("教員: " + (e.author_name || "不明"));
        return '<div class="material-chunk" style="margin-bottom:10px">' +
          '<div class="material-chunk-loc">' + escHtml(who) +
          (e.endorsement_label ? ' ・ ' + escHtml(e.endorsement_label) : "") + '</div>' +
          (e.title ? '<div style="font-weight:600">' + escHtml(e.title) + '</div>' : "") +
          '<div class="material-chunk-text">' + escHtml(e.body || "") + '</div></div>';
      }).join("");
      // D層 (D3-6): 台帳の正直表示 — 検証状態を一行の事実として静かに併記
      appendLearnerLedgerLine(body, "component", componentId);
    } catch (_) {
      const b = pop.querySelector(".src-popup-body");
      if (b) b.textContent = "サーバーに接続できません。";
    }
  }

  // D層 (D3-6): 台帳の一行事実文を取得する。台帳未記帳 (404)・取得失敗時は null
  // （fail-closed）。段階ラベルと事実文のみで、数値スコアは扱わない。
  // 同一 (targetType, targetId) はセッション内でキャッシュする（再描画のたびに
  // 再取得しない。null＝未記帳もキャッシュして 404 の連打を避ける）。
  var _ledgerFactLineCache = {};
  // IK-0901: 台帳の対象の表示名（サーバの target_label。fetchLearnerLedgerFactLine と同じキー）。
  var _ledgerTargetLabelCache = {};
  // IK-1184: 根拠の線の一行（evidence_lines_fact。外部検証の「研究室の外の実行による確認があります（…）」を含む）。
  // サーバの学習者向け投影の文をそのまま描く（記帳者・ID・件数は投影が既に落としている — KT7）。キーが無ければ描かない。
  var _ledgerEvidenceLineCache = {};
  // IK-1188: 記録のある一行か（サーバの recorded。行があっても記録の無い「まだありません」の行は偽。
  // exists では選ばない — 状態 unknown・スコープ 0 の行が上限 3 を埋めた）。fetchLearnerLedgerFactLine と同じキー。
  var _ledgerRecordedCache = {};
  function learnerLedgerRecorded(targetType, targetId) {
    var key = state.courseId + "|" + targetType + "|" + targetId + "|" + focusQuerySuffix("?");
    return _ledgerRecordedCache[key] === true;
  }
  function learnerLedgerEvidenceLine(targetType, targetId) {
    var key = state.courseId + "|" + targetType + "|" + targetId + "|" + focusQuerySuffix("?");
    return _ledgerEvidenceLineCache[key] || "";
  }
  function learnerLedgerTargetLabel(targetType, targetId) {
    var key = state.courseId + "|" + targetType + "|" + targetId + "|" + focusQuerySuffix("?");
    return _ledgerTargetLabelCache[key] || "";
  }
  async function fetchLearnerLedgerFactLine(targetType, targetId) {
    if (!targetId || !state.courseId) return null;
    // IK-0899: 台帳の行キーは論文を含む（式の番号は論文の中でしか一意でない）。開いている
    // 論文（焦点論文）を添え、キャッシュも論文ごとに分ける。
    var focusSuffix = focusQuerySuffix("?");
    var cacheKey = state.courseId + "|" + targetType + "|" + targetId + "|" + focusSuffix;
    if (Object.prototype.hasOwnProperty.call(_ledgerFactLineCache, cacheKey)) {
      return _ledgerFactLineCache[cacheKey];
    }
    var text = null;
    try {
      const res = await apiFetch("/learning/courses/" + state.courseId +
        "/ledger/" + encodeURIComponent(targetType) + "/" + encodeURIComponent(targetId) + focusSuffix);
      if (res.ok) {
        const data = await res.json();
        if (data && data.fact_line) {
          text = data.fact_line;
          // IK-0901: 行の主語はサーバの表示名（式は印字番号。TeX のラベル・空を主語にしない）。
          if (data.target_label) _ledgerTargetLabelCache[cacheKey] = String(data.target_label);
          var axes = (data.scopes || []).map(function (s) {
            return [s.condition, s.domain, s.precision, s.system].filter(Boolean).join(" / ");
          }).filter(Boolean);
          if (axes.length > 1) text += "（記録された検証スコープ: " + axes.join("；") + "）";
          // IK-0855: 部品を理論操作グラフの段へ写して引いた記録なら、どの段の記録かを添える
          if (data.target_note) text += " " + data.target_note;
          if (data.evidence_lines_fact) _ledgerEvidenceLineCache[cacheKey] = String(data.evidence_lines_fact);
          _ledgerRecordedCache[cacheKey] = data.recorded === true;
        }
      }
    } catch (_) { /* fail-closed */ }
    _ledgerFactLineCache[cacheKey] = text;
    return text;
  }

  // 台帳一行の共通様式（component ポップアップと出典タブで同一の見た目にする）。
  function makeLedgerLineDiv(text) {
    var div = document.createElement("div");
    div.className = "learner-ledger-line";
    div.style.cssText = "margin-top:8px;padding-top:6px;border-top:1px dashed var(--color-border,#ddd);" +
      "font-size:12px;color:var(--color-text-secondary,#64748b)";
    div.textContent = text;
    return div;
  }

  // D層 (D3-6): 対象 claim/equation/component の検証状態の一行事実文を併記する。
  // IK-0971: 行の無い対象もサーバは 200（exists:false・「まだ記帳されていません」）を返すので
  // 一行が出る。404（対象が無い・教材外）・取得失敗時だけセクション自体を出さない（fail-closed）。
  // 検証済みスコープも未記帳も同じ精度で示す（§8-1・8-2 — 不安を煽らない中立文言）。
  async function appendLearnerLedgerLine(container, targetType, targetId) {
    if (!container) return;
    var text = await fetchLearnerLedgerFactLine(targetType, targetId);
    if (text) container.appendChild(makeLedgerLineDiv(text));
    // IK-1184: fact_line の次の行に根拠の線の一行（外部検証を含む）
    var evidence = text ? learnerLedgerEvidenceLine(targetType, targetId) : "";
    if (evidence) container.appendChild(makeLedgerLineDiv(evidence));
  }

  // ── 分野の地図: 学習パス提案カード (Issue C-3, 仕様書 §8) ─────────────
  // 表示規則: 各ステップに出所 (教材 / AI一般知識) と状態を明示。行間ステップは
  // 「先生に聞くポイント」として質問テンプレートを添付。暗黙の前提は台帳状態を
  // そのまま表示するのみ (評価しない)。終端は可能なら並置 + 「自分で繋ぐ」入力。
  // 評価語・推薦理由・誘導文言は置かない。
  var atlasCardSeq = 0;
  var atlasPathCards = {}; // card_key → card (再描画・決定ハンドラ用)

  function registerAtlasPathCard(card) {
    if (!card) return null;
    card.card_key = "apc-" + (++atlasCardSeq);
    card.decision = card.decision || ""; // proceed/edit/dismiss 後の再描画用
    atlasPathCards[card.card_key] = card;
    return card;
  }

  function renderAtlasPathStep(step, isJuxta) {
    var html = '<div class="atlas-path-step' + (step.is_gap ? " gap" : "") + '">';
    html += '<span class="atlas-path-step-label">' + escHtml(step.label || "") + '</span>';
    if (step.status_label) {
      html += '<span class="atlas-path-badge">' + escHtml(step.status_label) + '</span>';
    }
    html += '<span class="atlas-path-badge ' +
      (step.source === "model_knowledge" ? "src-model" : "src-material") + '">' +
      escHtml(step.source_label || "") + '</span>';
    if (step.is_gap && step.teacher_question) {
      html += '<p class="atlas-path-teacherq">先生に聞くポイント: ' + escHtml(step.teacher_question) + '</p>';
    } else if (step.ledger_note) {
      html += '<p class="atlas-path-note">' + escHtml(step.ledger_note) + '</p>';
    }
    if (!isJuxta && step.visited_note) {
      html += '<p class="atlas-path-note">' + escHtml(step.visited_note) + '</p>';
    }
    return html + "</div>";
  }

  function renderAtlasPathCard(card) {
    var html = '<div class="atlas-path-card" data-card-key="' + escHtml(card.card_key || "") + '">';
    html += '<div class="atlas-path-title">学習パスの候補 — 「' + escHtml((card.target || {}).label || "") + '」から</div>';
    if (card.current_thread) {
      html += '<div class="atlas-path-thread">いまの糸: ' + escHtml(card.current_thread) + '</div>';
    }
    (card.steps || []).forEach(function (step) { html += renderAtlasPathStep(step, false); });
    (card.notes || []).forEach(function (note) {
      html += '<p class="atlas-path-note">' + escHtml(note) + '</p>';
    });

    var terminal = card.terminal || {};
    html += '<div class="atlas-path-terminal">';
    if (terminal.mode === "juxtapose" && (terminal.pair || []).length === 2) {
      // 並置: 2つの構造を黙って並べる。接続の言語化はしない (§8)
      html += '<div class="atlas-path-juxta">';
      terminal.pair.forEach(function (step) {
        html += '<div class="atlas-path-juxta-cell">' + renderAtlasPathStep(step, true) + '</div>';
      });
      html += '</div>';
    }
    if (terminal.connect_input) {
      html += '<div class="atlas-path-connect">'
        + '<input type="text" class="atlas-path-connect-input" placeholder="自分で繋ぐ（自分の言葉で）">'
        + '<button class="lx-ghost atlas-path-connect-save" type="button">記録する</button>'
        + '</div>';
      html += '<p class="atlas-path-connect-ack atlas-path-decided" style="display:none">自分の言葉で記録しました。</p>';
    }
    html += '</div>';

    if (card.decision === "dismiss") {
      html += '<p class="atlas-path-decided">この提案は閉じ、記録に残しました。</p>';
    } else if (card.decision === "proceed") {
      html += '<p class="atlas-path-decided">この糸で進んでいます。</p>';
    } else {
      html += '<div class="atlas-path-decisions">'
        + '<button class="lx-ghost atlas-path-decide" data-decision="proceed" type="button">この糸で進む</button>'
        + '<button class="lx-ghost secondary atlas-path-decide" data-decision="edit" type="button">編集する</button>'
        + '<button class="lx-ghost secondary atlas-path-decide" data-decision="dismiss" type="button">今はやめる</button>'
        + '</div>';
    }
    return html + "</div>";
  }

  // 三択 ([この糸で進む]/[編集する]/[今はやめる]) と「自分で繋ぐ」の記録。
  // 却下 (今はやめる) も interest_traces に記録する — 情報を落とさない。
  async function postAtlasPathDecision(card, decision, learnerText) {
    try {
      await apiFetch("/learning/courses/" + state.courseId + "/atlas/path-decision", {
        method: "POST",
        body: JSON.stringify({
          node_id: (card.target || {}).node_id || "",
          node_label: (card.target || {}).label || "",
          level: card.level || 1,
          skeleton_version: card.skeleton_version || "",
          decision: decision,
          learner_text: learnerText || "",
          steps: (card.steps || []).map(function (s) { return s.label; }),
          topic_id: state.currentTopicId || null,
        }),
      });
    } catch (e) { /* best-effort: 記録失敗で操作は止めない */ }
  }

  function bindAtlasPathCards(container) {
    container.querySelectorAll(".atlas-path-card").forEach(function (cardEl) {
      var card = atlasPathCards[cardEl.getAttribute("data-card-key")];
      if (!card) return;
      cardEl.querySelectorAll(".atlas-path-decide").forEach(function (btn) {
        btn.addEventListener("click", function () {
          var decision = this.getAttribute("data-decision");
          postAtlasPathDecision(card, decision);
          if (decision === "proceed") {
            card.decision = "proceed";
            var first = (card.steps || [])[0];
            if (first) {
              sendMessage("この学習パスで進めたい。まず「" + first.label + "」から説明して", {
                atlas_context: {
                  node_id: (card.target || {}).node_id || "",
                  level: card.level || 1,
                  skeleton_version: card.skeleton_version || "",
                  action: "path_proceed",
                  node_label: (card.target || {}).label || "",
                },
              });
            } else {
              renderChat();
            }
          } else if (decision === "edit") {
            // 本人の言葉で編集して送る (§1.2-5): パスの文字列を入力欄に展開する
            var input = document.getElementById("chat-input");
            if (input) {
              input.value = "この学習パスを編集したい: " +
                (card.steps || []).map(function (s) { return s.label; }).join(" → ");
              input.focus();
            }
          } else if (decision === "dismiss") {
            card.decision = "dismiss";
            renderChat();
          }
        });
      });
      var saveBtn = cardEl.querySelector(".atlas-path-connect-save");
      if (saveBtn) {
        saveBtn.addEventListener("click", function () {
          var input = cardEl.querySelector(".atlas-path-connect-input");
          var text = input ? input.value.trim() : "";
          if (!text) return;
          postAtlasPathDecision(card, "connect", text);
          var ack = cardEl.querySelector(".atlas-path-connect-ack");
          if (ack) ack.style.display = "";
          if (input) input.value = "";
        });
      }
    });
  }

  function renderNextActions(actions) {
    var html = '<div class="learning-actions">';
    actions.forEach(function (action) {
      html += '<button class="suggest-btn learning-action-btn"'
        + ' data-suggest="' + escHtml(action.message || action.label || "") + '"'
        + ' data-support-action="' + escHtml(action.type || "") + '"'
        + (action.target_topic_id ? ' data-target-topic-id="' + escHtml(action.target_topic_id) + '"' : "")
        + '>' + escHtml(action.label || action.message || "次へ") + '</button>';
    });
    return html + "</div>";
  }

  // ── Render: Right panel ────────────────────────────────────────────
  function renderRightPanel() {
    renderContextTab();
    renderProgressTab();
    renderSourcesTab();
  }

  // ── 誤解メモ（是正 F5 / 六つのレンズ 提案3） ───────────────────────────
  // 誤解メモは AI が訂正マーカーの文字列一致で見つけた**候補**にすぎない。候補には
  // 「誤解」「間違い」と断定する文言を使わず、確定（confirmed）したものにだけ使う。
  // 件数バッジは出さない（判決の数を積み上げない）。表示を絞るときは古い順に畳む
  // （消さない・P4）。最新3件だけを一等地に出すのは tension ダイジェストと同じ制約。
  const MISCONCEPTION_VISIBLE_CANDIDATES = 3;
  const MISCONCEPTION_VISIBLE_CONFIRMED = 5;
  const MISCONCEPTION_NO_CORRECTION_FACT =
    "AI が訂正を示唆しましたが、訂正文を抽出できませんでした。";

  function isCandidateMisconception(m) {
    return !!m && (!m.status || m.status === "candidate");
  }

  function isConfirmedMisconception(m) {
    return !!m && m.status === "confirmed";
  }

  function isDismissedMisconception(m) {
    return !!m && m.status === "dismissed";
  }

  function misconceptionBodyHtml(m) {
    var html = '<div class="mc-wrong">『' + escHtml(m.wrong || "") + "』</div>";
    if (m.correct) {
      html += '<div class="mc-correct">AI の訂正: ' + escHtml(m.correct) + "</div>";
    } else {
      html += '<div class="mc-correct mc-no-correction">' +
        escHtml(MISCONCEPTION_NO_CORRECTION_FACT) + "</div>";
    }
    return html;
  }

  function misconceptionCandidateCardHtml(m) {
    var id = escHtml(m.id || "");
    var html = '<div class="cc mc-annotation mc-candidate" data-mc-card="' + id + '">';
    html += '<div class="lb">' + escHtml(m.label || "訂正の提案") + "（未確認）</div>";
    html += misconceptionBodyHtml(m);
    html += '<div class="lx-trace-actions" data-ui-anchor="rightpanel.misconception-review">';
    html += '<button class="lx-ghost" data-mc-decision="agreed" data-mc-id="' + id +
      '">そう、これは私の誤解だった</button>';
    html += '<button class="lx-ghost secondary" data-mc-decision="disagreed" data-mc-id="' + id +
      '">これは誤解ではない</button>';
    html += '<button class="lx-ghost secondary" data-mc-decision="verdict_wrong" data-mc-id="' + id +
      '">AI の訂正のほうが違う</button>';
    html += '<button class="lx-ghost secondary" data-mc-defer="' + id + '">あとで</button>';
    html += "</div></div>";
    return html;
  }

  function misconceptionRecordCardHtml(m, cls) {
    var html = '<div class="cc mc-annotation ' + cls + '">';
    html += '<div class="lb">⚑ ' + escHtml(m.label || "訂正") + "</div>";
    html += misconceptionBodyHtml(m);
    return html + "</div>";
  }

  function renderMisconceptionSection(topic) {
    const personalLayer = state.personalLayer || {};
    const misconsByTopic = personalLayer.misconceptions_by_topic || {};
    const entries = topic ? (misconsByTopic[topic.id] || []) : [];
    if (!entries.length) return "";

    const candidates = entries.filter(function (m) {
      return isCandidateMisconception(m) && !state.misconceptionDeferred[m.id];
    });
    const confirmed = entries.filter(isConfirmedMisconception);
    const dismissed = entries.filter(isDismissedMisconception);

    let html = "";

    if (candidates.length) {
      html += '<div class="ps mc-candidates"><h4>AI が訂正を提案した箇所（未確認）</h4>';
      html += '<div class="mc-layer-note">AI の応答に訂正の気配があった箇所です。' +
        'あなたの理解だったのかどうかは、あなたが決めます。答えなくても構いません。</div>';
      candidates.slice(0, MISCONCEPTION_VISIBLE_CANDIDATES).forEach(function (m) {
        html += misconceptionCandidateCardHtml(m);
      });
      const olderCandidates = candidates.slice(MISCONCEPTION_VISIBLE_CANDIDATES);
      if (olderCandidates.length) {
        html += '<details class="mc-older"><summary>これより前の提案も見る</summary>';
        olderCandidates.forEach(function (m) {
          html += misconceptionCandidateCardHtml(m);
        });
        html += "</details>";
      }
      html += "</div>";
    }

    if (confirmed.length) {
      html += '<div class="ps mc-confirmed"><h4>あなたが確定した誤解メモ</h4>';
      html += '<div class="mc-layer-note">あなたが「自分の誤解だった」と確定した記録です。</div>';
      confirmed.slice(0, MISCONCEPTION_VISIBLE_CONFIRMED).forEach(function (m) {
        html += misconceptionRecordCardHtml(m, "mc-confirmed-row");
      });
      const olderConfirmed = confirmed.slice(MISCONCEPTION_VISIBLE_CONFIRMED);
      if (olderConfirmed.length) {
        html += '<details class="mc-older"><summary>これより前の記録も見る</summary>';
        olderConfirmed.forEach(function (m) {
          html += misconceptionRecordCardHtml(m, "mc-confirmed-row");
        });
        html += "</details>";
      }
      html += "</div>";
    }

    if (dismissed.length) {
      html += '<div class="ps mc-dismissed">';
      html += '<details class="mc-older"><summary>受け入れなかった訂正も見る</summary>';
      html += '<div class="mc-layer-note">あなたが受け入れなかった訂正です。記録は消えません。</div>';
      dismissed.forEach(function (m) {
        html += misconceptionRecordCardHtml(m, "mc-dismissed-row");
      });
      html += "</details></div>";
    }

    return html;
  }

  function bindMisconceptionActions(el) {
    if (!el) return;
    el.querySelectorAll("[data-mc-decision]").forEach(function (b) {
      b.addEventListener("click", function () {
        reviewMisconception(
          this.getAttribute("data-mc-id"), this.getAttribute("data-mc-decision"),
        );
      });
    });
    el.querySelectorAll("[data-mc-defer]").forEach(function (b) {
      b.addEventListener("click", function () {
        // 今セッション中は隠すだけ（候補のまま保持する。押し付けない）。
        state.misconceptionDeferred[this.getAttribute("data-mc-defer")] = true;
        renderContextTab();
      });
    });
  }

  async function reviewMisconception(entryId, decision) {
    if (!entryId || !decision || !state.courseId || !state.currentTopicId) return;
    try {
      const res = await apiFetch(
        "/learning/courses/" + encodeURIComponent(state.courseId) +
          "/topics/" + encodeURIComponent(state.currentTopicId) +
          "/misconceptions/" + encodeURIComponent(entryId) + "/review",
        { method: "POST", body: JSON.stringify({ decision: decision }) },
      );
      if (res.ok) {
        const data = await res.json();
        if (data && data.personal_layer) {
          state.personalLayer = data.personal_layer;
        }
      }
    } catch (_) { /* best-effort: 失敗しても学習を止めない */ }
    renderSidebar();
    renderContextTab();
  }

  function renderContextTab() {
    const el = document.getElementById("tab-context");
    if (!state.course || !state.currentTopicId) {
      el.innerHTML = '<div class="ps"><div class="cc">トピックを選択してください</div></div>';
      return;
    }
    if (isDiscussMode()) {
      el.innerHTML = '<div class="ps"><div class="cc">論文と議論しています。特定のトピックには紐づきません。</div></div>';
      return;
    }

    const topic = (state.course.topics || []).find(function (t) { return t.id === state.currentTopicId; });
    const chapter = (state.course.chapters || [])[topic ? topic.chapter_index : 0];

    let html = "";

    if (state.learningSupport && state.learningSupport.origin) {
      var origin = state.learningSupport.origin;
      html += '<div class="ps learning-support-panel"><h4>' + escHtml(state.learningSupport.status_label || "詳細説明中") + '</h4>';
      html += '<div class="cc"><div class="lb">元の学習パス</div>';
      html += '<strong>' + escHtml(origin.topic_title || "") + '</strong>';
      if (origin.chapter_title) html += '<br>' + escHtml(origin.chapter_title);
      html += '<div class="learning-support-inline-actions">';
      html += '<button class="suggest-btn" data-suggest="学習パスに戻る" data-support-action="return_to_learning_path" data-target-topic-id="' + escHtml(origin.topic_id || "") + '">学習パスに戻る</button>';
      html += '</div></div></div>';
    }

    // Current topic
    html += '<div class="ps"><h4>現在のトピック</h4>';
    html += '<div class="cc"><div class="lb">学習中</div>';
    html += '<strong style="color:var(--color-text-primary)">' + escHtml(topic ? topic.title : "") + "</strong><br>";
    html += escHtml(chapter ? chapter.title : "") + "</div></div>";

    // Prerequisites
    if (topic && topic.prerequisites && topic.prerequisites.length > 0) {
      html += '<div class="ps"><h4>このトピックの前提知識</h4><div class="pq">';
      topic.prerequisites.forEach(function (p) {
        const dotColor = p.status === "mastered" ? "#5DCAA5" :
                         p.status === "partial" ? "#EF9F27" : "#E24B4A";
        const stLabel = p.status === "mastered" ? "習得済み" :
                        p.status === "partial" ? "部分的" : "未着手";
        const stColor = p.status === "mastered" ? "var(--color-text-success)" :
                        p.status === "partial" ? "var(--color-text-warning)" : "var(--color-text-danger)";
        html += '<div class="pq-i" data-prereq="' + escHtml(p.name) + '">';
        html += '<span class="pq-d" style="background:' + dotColor + '"></span>';
        html += escHtml(p.name);
        html += '<span class="pq-st" style="color:' + stColor + '">' + stLabel + "</span></div>";
      });
      html += "</div></div>";
    }

    // Issue #145: 誤解メモは personal_layer から取得（マスターデータには含まれない）
    // 是正 F5: 候補 / 確定 / 却下を分けて描く（renderMisconceptionSection）。
    html += renderMisconceptionSection(topic);

    el.innerHTML = html;

    bindMisconceptionActions(el);

    // Bind prerequisite clicks
    el.querySelectorAll("[data-prereq]").forEach(function (pEl) {
      pEl.addEventListener("click", function () {
        var payload = Session.contextPayload();
        sendMessage(this.getAttribute("data-prereq") + "について教えてください", payload);
      });
    });
    el.querySelectorAll('[data-support-action="return_to_learning_path"]').forEach(function (btn) {
      btn.addEventListener("click", function () {
        var origin = Session.detourOrigin();
        var targetTopicId = this.getAttribute("data-target-topic-id") ||
          (origin && origin.topic_id);
        returnToLearningPath(targetTopicId);
      });
    });
  }

  function renderProgressTab() {
    const el = document.getElementById("tab-progress");
    if (!state.course) {
      el.innerHTML = "";
      updateProgressTabDot();
      return;
    }
    const p = state.course.progress || {};
    let html = "";

    html += '<div class="progress-head"><h3>あなたの学習の現在地</h3>' +
      '<p>コース全体のどこにいるか、寄り道中ならどこへ戻ればいいかが分かります。</p></div>';

    // ① コース行程（位置・復帰レイヤー）
    html += renderJourneyBlock();

    // ② 問いの軌跡（資産化レイヤー・mock）
    html += renderProblemTrails();

    // 既存の学習サマリ（章ごとの進捗など）は補助情報として下に残す。
    html += '<div class="progress-head" style="margin:20px 0 8px"><h3 style="font-size:14px">学習サマリ</h3></div>';
    html += '<div class="ps"><div class="prog-ov">';
    html += '<div class="prog-card"><div class="val" style="color:var(--color-text-info)">' + (p.learning_concepts || 0) + '</div><div class="lbl">学習中</div></div>';
    // 是正 F5: 数に入るのは本人が確定した誤解メモだけ（AI の候補は数えない）。
    html += '<div class="prog-card"><div class="val" style="color:var(--color-text-warning)">' + (p.misconceptions || 0) + '</div><div class="lbl">確定した誤解メモ</div></div>';
    // 2026-09-05: 「連続学習日数」のカードを撤去（理解サイクル UC4）。
    html += "</div></div>";

    html += '<div class="ps"><h4>章ごとの進捗</h4>';
    (state.course.chapters || []).forEach(function (ch, i) {
      const pct = ch.progress_pct || 0;
      const barColor = pct >= 100 ? "#5DCAA5" : pct > 0 ? "#378ADD" : "transparent";
      const label = pct >= 100 ? "完了" : pct > 0 ? pct + "%" : "--";
      const labelColor = pct > 0 ? "var(--color-text-secondary)" : "var(--color-text-tertiary)";
      html += '<div class="pi"><span style="width:110px">' + (i + 1) + ". " + escHtml(ch.title) + "</span>";
      html += '<div class="pb"><div class="pf" style="width:' + pct + "%;background:" + barColor + '"></div></div>';
      html += '<span style="font-size:11px;color:' + labelColor + '">' + label + "</span></div>";
    });
    html += "</div>";

    html += '<p class="lx-note">数を消すためのリストではありません。点数やランキングではなく、自分の関心がどこへ向かったかを見るための地図です。</p>';

    el.innerHTML = html;

    // interest-traces を未取得なら遅延ロード（取得後 renderProgressTab を再実行）。
    if (state.interestTraces === null) {
      loadInterestTraces();
    }
    bindProgressTabEvents(el);

    // Phase P-1: 「わたしの地図」との相互リンク（問いの軌跡→地図上の位置）。
    // 未ロード時は静的コンテナが無いため実質何もしない（fail-closed）。
    if (window.PersonalMap) {
      var trajList = document.getElementById("lx-trajectory-list");
      if (trajList) window.PersonalMap.annotateTrajectoryList(trajList);
    }
    updateProgressTabDot();
  }

  // コース行程ブロック（全行程レール＋現在地＋一本パス＋戻りCTA）。
  function renderJourneyBlock() {
    var ordered = _getOrderedTopics();
    var total = ordered.length || 1;
    var chapters = state.course.chapters || [];
    var nChap = chapters.length || 1;

    var inDetour = Session.inDetour();
    var origin = inDetour ? Session.detourOrigin() : null;
    var baseTopicId = (origin && origin.topic_id) || state.currentTopicId;
    var baseIdx = ordered.findIndex(function (t) { return t.id === baseTopicId; });
    if (baseIdx < 0) baseIdx = 0;
    var baseTopic = ordered[baseIdx] || {};
    var curChap = (typeof baseTopic.chapter_index === "number") ? baseTopic.chapter_index : 0;
    var baseTitle = baseTopic.title || (origin && origin.topic_title) || "現在のトピック";

    // 到達率・進捗バーは実進捗（chapters[].progress_pct の平均）。現在地マーカーは現在位置。
    var pctVals = chapters.map(function (c) {
      return typeof c.progress_pct === "number" ? c.progress_pct : 0;
    });
    var reachedPct = pctVals.length
      ? Math.round(pctVals.reduce(function (a, b) { return a + b; }, 0) / pctVals.length) : 0;
    var positionPct = Math.round((baseIdx + 1) / total * 100);

    var html = '<div class="lx-journey"><div class="lx-journey-head">';
    html += '<span class="t">' + escHtml(state.course.title || "コース") + '</span>';
    html += '<span class="pct">全' + nChap + '章 ・ ' + reachedPct + '% 到達</span></div>';

    // 全行程レール：done バー＝実進捗、here マーカー＝現在位置（戻る場所）
    html += '<div class="lx-track" aria-hidden="true"><div class="lx-done" style="width:' + reachedPct + '%"></div>';
    for (var k = 1; k < nChap; k++) {
      html += '<div class="lx-tick" style="left:' + (k / nChap * 100) + '%"></div>';
    }
    html += '<div class="lx-here" style="left:' + positionPct + '%" title="本筋の現在地（戻る場所）"></div></div>';
    html += '<div class="lx-chapters">';
    chapters.forEach(function (ch, i) {
      html += '<span class="' + (i === curChap ? "cur" : "") + '">' + (i + 1) + "章</span>";
    });
    html += '</div>';

    // 本筋の現在地ラベル（セグメント精度があれば段番号を添える）
    var baseSeg = (origin && origin.segment_id) || 0;
    var baseLabel = baseTitle + (baseSeg > 0 ? " · 第" + (baseSeg + 1) + "段" : "");

    // 一本パス：本筋の現在地 →（寄り道中なら）寄り道先（入口となった問い本文）
    html += '<div class="lx-path">';
    html += '<span class="lx-seg course"><span class="pin"></span>' + escHtml(baseLabel) + '</span>';
    if (inDetour) {
      var detourRaw = (state.learningSupport &&
        (state.learningSupport.detour_label || state.learningSupport.status_label)) || "寄り道中";
      var detourLabel = detourRaw.length > 24 ? detourRaw.slice(0, 24) + "…" : detourRaw;
      html += '<span class="lx-conn detour">⟿</span>';
      html += '<span class="lx-seg detour"><span class="pin"></span>寄り道：' + escHtml(detourLabel) + '</span>';
    }
    html += '</div>';

    // 戻りCTA（寄り道中のみ）
    if (inDetour) {
      html += '<div class="lx-return-cta"><span class="r-text">いまは<b>寄り道中</b>。本筋の <b>' +
        escHtml(baseTitle) + '</b> に戻れます</span>' +
        '<button data-journey-return="' + escHtml(baseTopicId || "") + '">本筋へ戻る</button></div>';
    }
    html += '<p class="lx-journey-foot">寄り道に至るまでの細かな経路は記録していますが、ここでは戻り先だけを示します。</p>';
    html += '</div>';
    return html;
  }

  // 進捗タブのクリック配線（フィルタ・トレース操作・戻りCTA）。
  function bindProgressTabEvents(el) {
    el.querySelectorAll("[data-trace-filter]").forEach(function (b) {
      b.addEventListener("click", function () {
        state.traceFilter = this.getAttribute("data-trace-filter");
        renderProgressTab();
      });
    });
    el.querySelectorAll("[data-trace-return]").forEach(function (b) {
      b.addEventListener("click", function () {
        // まず元の往復へジャンプ（前後の文脈ごと見返せる）。前後の会話次第で同じ問いに
        // まともな答えが返る保証はないため、再送信は履歴に該当メッセージが無い場合の
        // フォールバックに限定する。
        if (jumpToChatMessage(this.getAttribute("data-trace-msg"))) return;
        var text = this.getAttribute("data-trace-return");
        if (text) sendMessage(text, Session.contextPayload());
      });
    });
    el.querySelectorAll("[data-journey-return]").forEach(function (b) {
      b.addEventListener("click", function () {
        returnToLearningPath(this.getAttribute("data-journey-return"));
      });
    });
    // 「解決済みにする」: interest_traces の status を実 API で更新（Stage 3）。
    el.querySelectorAll("[data-trace-resolve]").forEach(function (b) {
      b.addEventListener("click", function () {
        resolveTrace(this.getAttribute("data-trace-resolve"));
      });
    });
    // 「なぜ気になった？」(Internalization Prompt): その場で理由を言語化させ payload に保存。
    el.querySelectorAll("[data-trace-why]").forEach(function (b) {
      b.addEventListener("click", function () {
        openInternalizationInput(this);
      });
    });
    // 違和感ダイジェスト: [そう、これ] [違う] [あとで]（確定は本人のみ。P1）
    el.querySelectorAll("[data-tension-confirm]").forEach(function (b) {
      b.addEventListener("click", function () {
        openTensionConfirmInput(this.getAttribute("data-tension-confirm"));
      });
    });
    el.querySelectorAll("[data-tension-dismiss]").forEach(function (b) {
      b.addEventListener("click", function () {
        dismissTension(this.getAttribute("data-tension-dismiss"));
      });
    });
    el.querySelectorAll("[data-tension-defer]").forEach(function (b) {
      b.addEventListener("click", function () {
        state.tensionDeferred[this.getAttribute("data-tension-defer")] = true;
        renderProgressTab();  // 今セッション中は隠すだけ（candidate のまま保持）
      });
    });
    // 帰属候補の確認カード: [そう、これ] [違う] [あとで] + 様相の訂正チップ（P1）
    el.querySelectorAll("[data-anchor-confirm]").forEach(function (b) {
      b.addEventListener("click", function () {
        confirmAnchor(this.getAttribute("data-anchor-confirm"), "");
      });
    });
    el.querySelectorAll("[data-anchor-correct]").forEach(function (b) {
      b.addEventListener("click", function () {
        confirmAnchor(this.getAttribute("data-anchor-correct"), this.getAttribute("data-anchor-doubt"));
      });
    });
    el.querySelectorAll("[data-anchor-dismiss]").forEach(function (b) {
      b.addEventListener("click", function () {
        dismissAnchor(this.getAttribute("data-anchor-dismiss"));
      });
    });
    el.querySelectorAll("[data-anchor-defer]").forEach(function (b) {
      b.addEventListener("click", function () {
        state.anchorDeferred[this.getAttribute("data-anchor-defer")] = true;
        renderProgressTab();  // 今セッション中は隠すだけ（llm_candidate のまま保持）
      });
    });
  }

  // [そう、これ] の後にだけ任意の一行編集欄を出す（空のままでも open で確定できる）。
  function openTensionConfirmInput(traceId) {
    var card = document.querySelector('[data-tension-card="' + traceId + '"]');
    if (!card) return;
    var actions = card.querySelector(".lx-trace-actions");
    if (!actions) return;
    var box = document.createElement("div");
    box.className = "lx-why-input";
    box.innerHTML =
      '<textarea rows="2" placeholder="自分の言葉で言い直すと?（任意・空のままでも確定できます）"></textarea>' +
      '<div class="lx-why-actions"><button class="lx-ghost lx-tension-save">この違和感を引き受ける</button>' +
      '<button class="lx-ghost secondary lx-tension-cancel">やめる</button></div>';
    actions.replaceWith(box);
    var ta = box.querySelector("textarea");
    ta.focus();
    box.querySelector(".lx-tension-cancel").addEventListener("click", function () {
      renderProgressTab();
    });
    box.querySelector(".lx-tension-save").addEventListener("click", async function () {
      await confirmTension(traceId, (ta.value || "").trim());
    });
  }

  async function confirmTension(traceId, learnerText) {
    try {
      await apiFetch(
        "/learning/tension/" + encodeURIComponent(traceId) + "/confirm",
        { method: "POST", body: JSON.stringify({ learner_text: learnerText || "" }) }
      );
    } catch (_) { /* best-effort */ }
    await loadTensionDigest();
    loadInterestTraces();  // 確定した違和感は問いの軌跡に現れる
    refreshMarginMarks();  // 第 23 波 F1: 欄外の印にもすぐ出す
  }

  async function dismissTension(traceId) {
    try {
      await apiFetch(
        "/learning/tension/" + encodeURIComponent(traceId) + "/dismiss",
        { method: "POST", body: JSON.stringify({}) }
      );
    } catch (_) { /* best-effort */ }
    await loadTensionDigest();
    renderProgressTab();
  }

  // G3: 「候補ゼロ」と「取得できなかった」を区別するため、非 ok 応答/例外は
  // items:[] に丸めつつ _error フラグを立てる（renderTensionDigestCard が読む）。
  // P2: 開始時のコースIDを保持し、応答時に別コースへ切替済みなら state への書き込みを
  // 破棄する（コースAの候補がコースBの画面に残る汚染を防ぐ）。
  async function loadTensionDigest() {
    if (!state.courseId) return;
    var cid = state.courseId;
    try {
      var res = await apiFetch("/learning/courses/" + cid + "/tension/digest");
      var digest = res.ok ? await res.json() : { items: [], _error: true };
    } catch (_) {
      digest = { items: [], _error: true };
    }
    if (state.courseId !== cid) return; // 遅延応答ガード
    state.tensionDigest = digest;
  }

  // ── 構造帰属（Structure-Anchored Questions）Stage 2: ダイジェスト・本人確定 ──

  // P2: loadTensionDigest と同様、コース切替後の遅延応答を破棄する。
  async function loadAnchorDigest() {
    if (!state.courseId) return;
    var cid = state.courseId;
    try {
      var res = await apiFetch("/learning/courses/" + cid + "/anchors/digest");
      var digest = res.ok ? await res.json() : { items: [], _error: true };
    } catch (_) {
      digest = { items: [], _error: true };
    }
    if (state.courseId !== cid) return; // 遅延応答ガード
    state.anchorDigest = digest;
  }

  // 帰属を本人が確定/訂正する（doubtType は任意。空なら候補のまま確定）。
  // 応答は学習者向けに射影済み（IK-0411: ok / trace_id / status / notice / 各ラベル /
  // related_assumption.statement のみ）。confidence・reason・anchor_id は読まない。
  async function confirmAnchor(traceId, doubtType) {
    state.anchorNotice = "";
    try {
      var res = await apiFetch(
        "/learning/anchors/" + encodeURIComponent(traceId) + "/confirm",
        { method: "POST", body: JSON.stringify({ doubt_type: doubtType || "" }) }
      );
      // D層 (D3-6): 確定した anchor が分野で明示化済みの前提に対応していれば、
      // 事後に静かに併記する（通知・ポップアップにしない。帰属事実のみ）。
      if (res && res.ok) {
        var data = await res.json();
        state.anchorNotice = (data && typeof data.notice === "string") ? data.notice : "";
        var related = data && data.related_assumption;
        if (related && related.statement) {
          appendSystemNote(
            "この問いは、分野で明示化されている前提「" + related.statement + "」に関わっています。"
          );
        }
      }
    } catch (_) { /* best-effort */ }
    await loadAnchorDigest();
    loadInterestTraces();  // 確定した帰属は問いの軌跡のチップに現れる
    refreshMarginMarks();  // 第 23 波 F1: 欄外の印にもすぐ出す
  }

  // D層 (D3-6): チャット欄の末尾に静かな注記を 1 行足す（割り込み要素ゼロ）。
  function appendSystemNote(text) {
    var messages = document.getElementById("chat-area");
    if (!messages || !text) return;
    var div = document.createElement("div");
    div.style.cssText = "font-size:12px;color:var(--color-text-tertiary,#94a3b8);margin:6px 12px";
    div.textContent = text;
    messages.appendChild(div);
  }

  async function dismissAnchor(traceId) {
    state.anchorNotice = "";
    try {
      var res = await apiFetch(
        "/learning/anchors/" + encodeURIComponent(traceId) + "/dismiss",
        { method: "POST", body: JSON.stringify({}) }
      );
      if (res && res.ok) {
        var data = await res.json();
        state.anchorNotice = (data && typeof data.notice === "string") ? data.notice : "";
      }
    } catch (_) { /* best-effort */ }
    await loadAnchorDigest();
    renderProgressTab();
  }

  // 痕跡を「解決済み」にして問いの軌跡を再取得する（Stage 3）。
  async function resolveTrace(traceId) {
    if (!traceId || !state.courseId) return;
    try {
      var res = await apiFetch(
        "/learning/courses/" + state.courseId + "/interest-traces/" +
        encodeURIComponent(traceId) + "/resolve",
        { method: "POST", body: JSON.stringify({}) }
      );
      if (res.ok) loadInterestTraces();  // 再取得 → renderProgressTab
    } catch (_) { /* best-effort */ }
  }

  // Internalization Prompt: ボタンをインライン入力に差し替え、理由を保存する（Stage 4）。
  function openInternalizationInput(btn) {
    var traceId = btn.getAttribute("data-trace-id-why") || btn.getAttribute("data-trace-why");
    var box = document.createElement("div");
    box.className = "lx-why-input";
    box.innerHTML =
      '<textarea rows="2" placeholder="なぜ自分にとって重要だと感じた？（言葉にすると定着しやすくなります）"></textarea>' +
      '<div class="lx-why-actions"><button class="lx-ghost lx-why-save">保存</button>' +
      '<button class="lx-ghost secondary lx-why-cancel">やめる</button></div>';
    btn.replaceWith(box);
    var ta = box.querySelector("textarea");
    ta.focus();
    box.querySelector(".lx-why-cancel").addEventListener("click", function () {
      loadInterestTraces();  // 再描画で元に戻す
    });
    box.querySelector(".lx-why-save").addEventListener("click", async function () {
      var reason = (ta.value || "").trim();
      if (!reason) { ta.focus(); return; }
      try {
        await apiFetch(
          "/learning/courses/" + state.courseId + "/interest-traces/" +
          encodeURIComponent(traceId) + "/internalize",
          { method: "POST", body: JSON.stringify({ reason: reason }) }
        );
      } catch (_) { /* best-effort */ }
      loadInterestTraces();
    });
  }

  // ============ 出典タブ：信頼性レイヤーだけ（再設計）============
  // 3ブロックのみ: 全体格バナー / 根拠の合流(並列枝) / 参照した根拠カード。
  // 位置情報や問いの軌跡は持たせない（前者は進捗タブのコース行程、後者は問いの軌跡へ）。
  var TIER_LABEL = { approved: "承認", source: "原典", out_of_source: "参考" };
  function tierCls(tier) {
    return tier === "approved" ? "approved" : tier === "source" ? "source" : "oos";
  }

  function renderSourcesTab() {
    const el = document.getElementById("tab-sources");
    if (!state.course) {
      el.innerHTML = "";
      return;
    }
    let html = "";

    var overall = state.lastOverallTier;
    var srcs = state.lastSources || [];

    if (!overall) {
      html += '<div class="ps"><p class="lx-note" style="margin:0">質問するとこのタブに、回答が依拠した根拠と信頼性（tier）が表示されます。</p></div>';
    } else {
      // ⓪ 出所バナー: 教材 / 別の資料 / 出典を追えないモデル生成。
      var gMeta = groundingMeta(state.lastGrounding);
      if (gMeta) {
        var gNote = state.lastGrounding === "course_material"
          ? "このコースの教材に基づいて回答しています。"
          : state.lastGrounding === "other_material"
            ? "このコース以外の資料（システム内の他教材）を根拠に回答しています。"
            : "教材の根拠が見つからず、AIの一般知識のみで回答しています。内容の裏づけはありません。";
        html += '<div class="ps" style="border:none;padding:0 0 8px">';
        html += '<div class="lx-grounding-banner ' + gMeta.cls + '">' + gMeta.icon +
          ' <span><b>' + escHtml(gMeta.label) + '</b> — ' + gNote + '</span></div></div>';
      }
      // ① 全体格バナー（overall_tier）
      var oc = tierCls(overall);
      var note = (overall === "out_of_source")
        ? 'この回答は出典が提示できない<b>「参考」</b>情報です。教材の裏づけはないため、断定を避けます。'
        : 'この回答の格は <b>' + escHtml(TIER_LABEL[overall] || overall) +
          '</b>。複数の根拠のうち最も弱いものに合わせて、安全側で格付けしています。';
      html += '<div class="ps" style="border:none;padding:0">';
      html += '<div class="lx-overall ' + oc + '">' + lxTierIcon(overall) +
        '<span>' + note + '</span></div>';

      // ② 根拠の合流（並列の枝・順序なし）。最弱（=overall）に注記。
      if (srcs.length > 0) {
        // overall と同 tier の最初の根拠を「全体格を決めた最弱」として注記する。
        var weakestIdx = -1;
        srcs.forEach(function (s, i) {
          if (weakestIdx === -1 && s.tier === overall) weakestIdx = i;
        });
        html += '<p class="lx-sec-head">この回答が依拠した根拠</p>';
        html += '<div class="lx-merge"><div class="lx-merge-node"><span class="lx-ans">この回答</span></div>';
        html += '<div class="lx-merge-link" aria-hidden="true"></div><div class="lx-branches">';
        srcs.forEach(function (s, i) {
          var c = tierCls(s.tier);
          html += '<div class="lx-branch"><span class="lx-crumb ' + c + '"><span class="lx-sw"></span>' +
            escHtml(s.source_title || "不明な教材") +
            // 同じ論文からの出典を見分ける箇所の手がかり（節・冒頭。IK-0381）。
            (s.meta ? "・" + escHtml(s.meta) : "") +
            (s.tier === "out_of_source" ? "（根拠なし）" : "") +
            (s.cited === false ? "（本文では引用していません）" : "") + '</span>';
          if (i === weakestIdx && overall !== "approved") {
            html += '<span class="lx-weakest">← 全体格はこれに合わせる</span>';
          }
          html += '</div>';
        });
        html += '</div></div>';
        html += '<p class="lx-merge-foot">根拠は並列です。全体格は最も弱い根拠に安全側で引きずられます。</p>';
      } else if (overall === "out_of_source") {
        html += '<p class="lx-merge-foot">この回答に依拠できる教材根拠は見つかりませんでした。</p>';
      }

      // tier 凡例
      html += '<div class="lx-legend">' +
        '<span><i style="background:var(--lx-approved)"></i>承認</span>' +
        '<span><i style="background:var(--lx-source)"></i>原典</span>' +
        '<span><i style="background:var(--lx-oos)"></i>参考</span></div>';

      // ③ 参照した根拠カード
      if (srcs.length > 0) {
        html += '<p class="lx-sec-head">参照した根拠</p>';
        srcs.forEach(function (s) {
          var c = tierCls(s.tier);
          // D層 (D3-6): 台帳併記用にチャンク ID をカードへ持たせる（描画後に非同期併記）。
          html += '<div class="lx-src ' + c + '" data-lx-ledger-chunk="' + escHtml(s.chunk_id || "") + '"><div class="lx-src-top">';
          html += '<span class="lx-src-title">' + escHtml(s.source_title || "不明な教材") + '</span>';
          html += '<span class="lx-src-badges">';
          if (s.origin) html += '<span class="lx-origin-badge">' + escHtml(ORIGIN_LABEL[s.origin] || s.origin) + '</span>';
          html += '<span class="lx-badge ' + c + '">' + escHtml(TIER_LABEL[s.tier] || s.tier) + '</span></span></div>';
          if (s.cited === false) html += '<div class="lx-src-meta">この出典は回答本文では引用していません（回答の出所を決めた資料です）。</div>';
          // 第 25 周 第 5 波（IK-0996）: 同じ論文の別の版の同じ箇所を畳んだ事実文（サーバ文言の素通し）。
          if (s.version_note) html += '<div class="lx-src-meta">' + escHtml(s.version_note) + '</div>';
          if (s.meta) html += '<div class="lx-src-meta">' + escHtml(s.meta) +
            (s.tier === "source" ? "（未承認）" : "") + '</div>';
          if (s.tier === "out_of_source") {
            html += '<div class="lx-oos-note">この点は登録教材に十分な根拠が見つかりませんでした。断定は避けます。</div>';
          } else {
            if (s.quote) html += '<div class="lx-src-quote">「' + escHtml(s.quote) + '」</div>';
            // 類似度（cosine）の生値は描かない（数値非表示の原則。tier ラベルのみで足りる）。
          }
          html += '</div>';
        });
      }
      html += '</div>';
      html += '<p class="lx-note">出典タブは「いま見ている回答が信頼できるか」だけを扱います。過去の問いや寄り道は〈進捗〉タブへ。</p>';
    }

    // 既存: 登録済み教材 / 参照セクション（再設計対象外。コース教材情報として残す）
    const sources = state.course.sources || [];
    if (sources.length > 0) {
      html += '<div class="ps"><h4>登録済み教材</h4>';
      sources.forEach(function (s, i) {
        html += '<div class="src-item"><span class="src-num">' + (i + 1) + "</span>";
        html += '<div class="src-detail"><div class="src-title">' + escHtml(s.title) + "</div>";
        if (s.subtitle) html += '<div class="src-meta">' + escHtml(s.subtitle) + "</div>";
        if (s.license) html += '<div class="src-meta">' + escHtml(s.license) + "</div>";
        if (s.used_section) html += '<div class="src-used">' + escHtml(s.used_section) + "</div>";
        html += "</div></div>";
      });
      html += "</div>";
    }
    // 知識ランドスケープ（docs/features/knowledge_landscape_design.md §4.2/§10.2）:
    // 「分野の中の位置づけ」。データは LandscapeLayer と同一 fetch を共有し、配置が
    // 1件も無い / 取得失敗のときはセクションごと消す（fail-closed・LS6）。
    html += '<div class="ps lx-paper-placement" id="lx-paper-placement" ' +
      'data-ui-anchor="sources.paper-placement" hidden></div>';
    // このトピックの論理要素（2026-07-26 差し替え）。
    // 旧「本セッションで参照されたセクション」は course.referenced_sections（トピック→
    // component_id の内部対応表）をそのまま描画しており、学習者には内部ID（comp_001）と
    // agent クラス名しか伝わっていなかった。加えて見出しが事実と違った（セッション単位でも
    // セクションでもない）。ここでは教材本文の ⚓ チップと同じデータ（evidence_items）から
    // 要素名と要旨を出し、詳細は既存のチップのポップオーバー（component context API）へ
    // 送る（詳細表示の実装を二重に持たない）。
    const topicComponents = collectTopicComponentEvidence();
    if (topicComponents.length > 0) {
      html += '<div class="ps"><h4>このトピックの論理要素</h4>';
      html += '<p class="lx-note" style="margin-top:0">教材の本文に ⚓ で埋め込まれている要素です。' +
        '「教材の該当箇所へ」でその場の説明を開けます。</p>';
      topicComponents.forEach(function (c) {
        html += '<div class="lx-topic-component">';
        html += '<div class="lx-topic-component-title">' + escHtml(c.title) + '</div>';
        if (c.summary) {
          html += '<div class="lx-topic-component-summary">' + escHtml(c.summary) + '</div>';
        }
        if (c.hasAnchor) {
          html += '<button type="button" class="lx-topic-component-btn" data-lx-component-ref="' +
            escHtml(c.ref) + '">教材の該当箇所へ</button>';
        }
        html += '</div>';
      });
      html += "</div>";
    }

    // D層 (D3-6): 未検証合意リストの閲覧（プル型・読み取り専用。開いた人だけが見る）
    html += '<details class="ps" id="lx-open-assumptions"><summary style="cursor:pointer;font-size:12.5px;' +
      'color:var(--color-text-secondary)">このコースの教材で、検証の記録がない前提を見る</summary>' +
      '<div id="lx-open-assumptions-body" style="font-size:12px;margin-top:6px">' +
      '<span style="color:var(--color-text-tertiary)">開くと読み込みます…</span></div></details>';

    el.innerHTML = html;

    var openDetails = el.querySelector("#lx-open-assumptions");
    if (openDetails) {
      openDetails.addEventListener("toggle", function () {
        if (openDetails.open) loadLearnerOpenAssumptions();
      });
    }

    el.querySelectorAll("[data-lx-component-ref]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        jumpToMaterialEvidenceChip(this.getAttribute("data-lx-component-ref") || "");
      });
    });

    // D層 (D3-6): 根拠カードへ台帳の検証状態を一行併記（非同期・fail-closed）。
    annotateSourceCardsWithLedger(el);

    // 知識ランドスケープ: 「分野の中の位置づけ」を非同期で埋める（annotateSourceCardsWithLedger
    // と同じ後付け方式。データが揃うまでセクションは hidden のまま）。
    renderPaperPlacementSection(el);
  }

  // ============ 分野の中の位置づけ（知識ランドスケープ, 学習者側）============
  // 設計正本: docs/features/knowledge_landscape_design.md §4.2（受講者 UX）・§10.2。
  // 不変条項: LS1（断定しない）/ LS4（reason + 原文逐語 quote を必ず併記）/
  // LS5（weight・confidence の生数値を出さない — サーバが返す段階ラベルのみ）/
  // LS6（データ無し・取得失敗はセクションごと非表示）/ LS8（コーパス事実行）。
  // 取得は window.LandscapeLayer.getData(courseId)（オーバーレイの「論文の位置」
  // レイヤーと同一 fetch・コース単位キャッシュを共有する）。
  function renderPaperPlacementSection(root) {
    if (!root) return;
    var box = root.querySelector("#lx-paper-placement");
    if (!box) return;
    if (!window.LandscapeLayer || !state.courseId) { box.remove(); return; }
    var courseId = state.courseId;
    Promise.resolve(window.LandscapeLayer.getData(courseId))
      .then(function (data) {
        // コース切替後に届いた遅延応答は破棄する（別コースの出典タブに描かない）。
        if (courseId !== state.courseId) return;
        if (!box.isConnected) return;
        var docs = (data && data.documents) || [];
        var placed = docs.filter(function (d) {
          return d && Array.isArray(d.placements) && d.placements.length;
        });
        if (!placed.length) { box.remove(); return; } // fail-closed: 節ごと出さない
        // 節が出るときだけ、配置ゼロの論文の事実文を併記する（AB1: 一致ゼロは発見）。
        // 節内に配置済みが1件も無い場合は上で消える — データ無しと取得失敗の区別が
        // つかないため（category_gap_candidates_design.md §4.5 の裁定）。
        box.innerHTML = buildPaperPlacementHtml(data, placed);
        box.hidden = false;
      })
      .catch(function () {
        if (box.isConnected) box.remove(); // fail-closed
      });
  }

  function buildPaperPlacementHtml(data, placedDocs) {
    var html = "<h4>分野の中の位置づけ</h4>";
    html += '<p class="lx-note" style="margin-top:0">この論文が分野の地図のどのあたりと' +
      'つながるかの一覧です。ひとつの論文が複数の領域に載ることがあります。</p>';
    placedDocs.forEach(function (doc) {
      html += '<div class="lx-placement-doc">';
      html += '<div class="lx-placement-title">' + escHtml(doc.title || "無題の論文") + "</div>";
      (doc.placements || []).forEach(function (p) {
        var chipBits = [];
        if (p.perspective_label) chipBits.push(p.perspective_label);
        if (p.weight_label) chipBits.push(p.weight_label);
        html += '<div class="lx-placement-row">';
        html += '<span class="lx-placement-chip">' + escHtml(p.node_label || p.node_id || "") +
          (chipBits.length ? "（" + escHtml(chipBits.join("・")) + "）" : "") + "</span>";
        if (p.provenance_label) {
          html += '<span class="lx-placement-prov">' + escHtml(p.provenance_label) + "</span>";
        }
        var evidence = (p.evidence || []).filter(function (ev) { return ev && ev.quote; });
        if (p.reason || evidence.length) {
          html += '<details class="lx-placement-detail"><summary>根拠を見る</summary>';
          // IK-0967 / IK-0677: 理由は「AIの要約」の印、引用には出所の印（文はサーバが解決）。
          if (p.reason) {
            html += '<div class="lx-placement-reason">' +
              (p.reason_label ? "〔" + escHtml(p.reason_label) + "〕" : "") +
              escHtml(p.reason) + "</div>";
          }
          if (p.reason && p.reason_note) {
            html += '<div class="lx-placement-reason-note">' + escHtml(p.reason_note) + "</div>";
          }
          evidence.forEach(function (ev) {
            html += '<div class="lx-placement-quote">「' + escHtml(ev.quote) + "」</div>";
            if (ev.source_label) {
              html += '<div class="lx-placement-quote-source">' + escHtml(ev.source_label) + "</div>";
            }
          });
          html += "</details>";
        }
        html += "</div>";
      });
      html += "</div>";
    });
    // AB1（一致ゼロは発見）: 配置ゼロの論文を沈黙で飛ばさず、同じ通常テキストで並べる。
    html += buildPaperPlacementUnplacedHtml(data);
    // LS8: 何件のコーパス・どの骨格版・AI推定を含むかを事実文で明示する。
    html += '<p class="lx-placement-fact">' + escHtml(paperPlacementCorpusFact(data)) + "</p>";
    return html;
  }

  // 配置ゼロの論文の事実文（category_gap_candidates_design.md §4.5 の裁定）。
  // アイコン・エラー色・行動喚起・件数は付けない（LS1 / LS5 / AB1）。地図の版が
  // 引けないときは何も出さない（推測した版番号を事実文に書かない = fail-closed）。
  function buildPaperPlacementUnplacedHtml(data) {
    var unplaced = (data && data.unplaced_documents) || [];
    if (!unplaced.length) return "";
    var version = paperPlacementSkeletonVersion(data);
    if (!version) return "";
    var html = "";
    unplaced.forEach(function (doc) {
      if (!doc) return;
      html += '<div class="lx-placement-doc">';
      html += '<div class="lx-placement-title">' + escHtml(doc.title || "無題の論文") + "</div>";
      html += '<div class="lx-placement-fact">この論文は、現在の分野の地図（版 ' +
        escHtml(version) + "）のどの領域にも配置されていません。</div>";
      html += "</div>";
    });
    return html;
  }

  // 表示している地図の骨格版（landscape-layer.js の skeletonVersionText と同じ選び方。
  // サーバが skeleton_version を返すならそれを使う — 事実文の版を二重に導出しない）。
  function paperPlacementSkeletonVersion(data) {
    var direct = data && data.skeleton_version ? String(data.skeleton_version) : "";
    if (direct) return direct;
    var domains = (data && data.domains) || [];
    var picked = null;
    domains.forEach(function (d) { if (!picked && d && d.is_course_map) picked = d; });
    if (!picked && domains.length) picked = domains[0];
    return picked && picked.frozen_version ? String(picked.frozen_version) : "";
  }

  // LS8 のコーパス事実行（landscape-layer.js の corpusFactText と同じ文面）。
  function paperPlacementCorpusFact(data) {
    var corpus = (data && data.corpus) || {};
    var n = typeof corpus.source_document_count === "number" ? corpus.source_document_count : 0;
    var version = paperPlacementSkeletonVersion(data);
    var inferred = ((data && data.documents) || []).some(function (d) {
      return ((d && d.placements) || []).some(function (p) { return p && p.status !== "confirmed"; });
    });
    var notes = [];
    // 版の呼び名は core/label_vocab.py::ATLAS_VERSION_PREFIX「地図 版 」の逐語ミラー（IK-0942）
    if (version) notes.push("地図 版 " + version);
    if (inferred) notes.push("AI推定を含む");
    var text = "登録済み論文 " + n + " 件の解析から生成";
    if (notes.length) text += "（" + notes.join("・") + "）";
    return text;
  }

  // D層 (D3-6): 出典タブの根拠カードに、そのチャンクに含まれる数式（equation）・
  // claim の台帳検証状態を一行の事実として併記する。学習者に開かれた ID 供給源は
  // equation は source-chunk API の formulas[].id（解析パイプラインの equation_id）、
  // claim は学習者向け読み取り専用 API `/chunks/{chunk_id}/claim-refs`（コース教材
  // 厳密一致のみを返す）。台帳未記帳 (404)・API 失敗時は何も出さない
  // （fail-closed: 台帳未記帳コースでは表示が一切変わらない）。数値は出さない。
  var _chunkEquationIdsCache = {};
  var _chunkClaimIdsCache = {};
  // IK-1188: 最新の回答の出典カードに、記帳のある台帳の一行を描いた対象の参照（種別と ID だけ・上限 3 = SA1）。
  // 次の問いの screen_context.visible_entities に where:"source_card_ledger" で載せ、文はサーバが台帳の投影から引く。
  const SOURCE_CARD_LEDGER_WHERE = "source_card_ledger";
  const SOURCE_CARD_LEDGER_MAX_REFS = 3;
  var _sourceCardLedgerRefs = [];
  var _sourceCardLedgerGen = 0;
  function noteSourceCardLedgerRef(gen, kind, id) {
    if (gen !== _sourceCardLedgerGen || !id) return;
    if (_sourceCardLedgerRefs.length >= SOURCE_CARD_LEDGER_MAX_REFS) return;
    for (var i = 0; i < _sourceCardLedgerRefs.length; i++) {
      if (_sourceCardLedgerRefs[i].type === kind && _sourceCardLedgerRefs[i].id === id) return;
    }
    _sourceCardLedgerRefs.push({ type: kind, id: String(id) });
  }
  function annotateSourceCardsWithLedger(root) {
    _sourceCardLedgerRefs = [];
    var gen = ++_sourceCardLedgerGen;
    if (!root || !state.courseId) return;
    var cards = root.querySelectorAll("[data-lx-ledger-chunk]");
    var seen = {};
    Array.prototype.forEach.call(cards, function (card) {
      var chunkId = card.getAttribute("data-lx-ledger-chunk");
      if (!chunkId || seen[chunkId]) return; // 同一チャンクの重複カードは最初の1枚だけ
      seen[chunkId] = true;
      annotateOneSourceCardLedger(card, chunkId, gen);
    });
  }

  async function annotateOneSourceCardLedger(card, chunkId, gen) {
    try {
      var entries = _chunkEquationIdsCache[chunkId];
      if (!entries) {
        entries = [];
        try {
          const res = await apiFetch("/learning/courses/" + state.courseId +
            "/source-chunk/" + encodeURIComponent(chunkId));
          if (res.ok) {
            const data = await res.json();
            var seenIds = {};
            ((data && data.formulas) || []).forEach(function (f) {
              var id = f && f.id ? String(f.id) : "";
              // パイプライン由来の equation_id のみ対象。旧フォーマット変換で付く
              // [[FORMULA_N]] やトピック教材の TOPIC_FORMULA_N は台帳対象ではない。
              if (!id || /^\[\[FORMULA_\d+\]\]$/.test(id) || /^TOPIC_FORMULA_/.test(id)) return;
              if (seenIds[id]) return;
              seenIds[id] = true;
              entries.push({ id: id, label: (f && f.label) ? String(f.label) : "" });
            });
          }
        } catch (_) { /* fail-closed */ }
        _chunkEquationIdsCache[chunkId] = entries;
      }
      // claim 拡張: チャンク→claim ID は学習者向け読み取り専用 API から解決する。
      // equation 経路の成否とは独立に fail-closed（一方の失敗が他方を巻き込まない）。
      var claimEntries = _chunkClaimIdsCache[chunkId];
      if (!claimEntries) {
        claimEntries = [];
        try {
          const cres = await apiFetch("/learning/courses/" + state.courseId +
            "/chunks/" + encodeURIComponent(chunkId) + "/claim-refs");
          if (cres.ok) {
            const cdata = await cres.json();
            ((cdata && cdata.claims) || []).forEach(function (c) {
              var id = c && c.id ? String(c.id) : "";
              if (!id) return;
              claimEntries.push({ id: id, label: (c && c.label) ? String(c.label) : "" });
            });
          }
        } catch (_) { /* fail-closed */ }
        _chunkClaimIdsCache[chunkId] = claimEntries;
      }
      var combined = entries.map(function (e) {
        return { kind: "equation", id: e.id, label: e.label, prefix: "数式 " };
      }).concat(claimEntries.map(function (e) {
        return { kind: "claim", id: e.id, label: e.label, prefix: "主張 " };
      }));
      // IK-0971: 同じ事実文は出典ごとに 1 行へ畳み、主語を並べる（「まだ記帳されていません」が
      // 式・主張ごとに反復しない）。1カード最大3行（過密防止）は畳んだ後の行数で維持する。
      var groups = [];
      var byText = {};
      for (var i = 0; i < combined.length; i++) {
        var text = await fetchLearnerLedgerFactLine(combined[i].kind, combined[i].id);
        if (!text) continue;
        // IK-0901: 主語はサーバの表示名を優先（式の TeX ラベル・空の主語で行を出さない）。
        var subject = learnerLedgerTargetLabel(combined[i].kind, combined[i].id) || combined[i].label;
        var group = byText[text];
        if (!group) {
          if (groups.length >= 3) continue;
          group = { text: text, subjects: [] };
          byText[text] = group;
          groups.push(group);
        }
        var named = subject ? (combined[i].prefix + subject) : "";
        if (named && group.subjects.indexOf(named) < 0) group.subjects.push(named);
        // IK-1188: 記帳のある一行を描いた対象だけ、次の問いの画面文脈へ参照を渡す
        if (learnerLedgerRecorded(combined[i].kind, combined[i].id)) {
          noteSourceCardLedgerRef(gen, combined[i].kind, combined[i].id);
        }
        // IK-1184: 根拠の線の一行は対象ごとの文なので、事実の一行の次に対象を添えて並べる
        var evidence = learnerLedgerEvidenceLine(combined[i].kind, combined[i].id);
        if (evidence) {
          if (!group.evidence) group.evidence = [];
          var evLine = named ? (named + " — " + evidence) : evidence;
          if (group.evidence.indexOf(evLine) < 0) group.evidence.push(evLine);
        }
      }
      groups.forEach(function (g) {
        var line = g.subjects.length ? (g.subjects.join("・") + " — " + g.text) : g.text;
        if (card.isConnected) card.appendChild(makeLedgerLineDiv(line));
        (g.evidence || []).forEach(function (ev) {
          if (card.isConnected) card.appendChild(makeLedgerLineDiv(ev));
        });
      });
    } catch (_) { /* fail-closed */ }
  }

  // D層 (D3-6): 未検証合意リスト（読み取り専用・台帳の投影）。
  // 台帳未記帳のコースでは何も出ない（fail-closed: セクションを畳んだまま空表示）。
  async function loadLearnerOpenAssumptions() {
    var body = document.getElementById("lx-open-assumptions-body");
    if (!body || !state.courseId) return;
    try {
      const res = await apiFetch("/learning/courses/" + state.courseId + "/open-assumptions");
      // IK-0853: 取得失敗と空を同じ文にしない（空の理由はサーバの事実文 empty_note）。
      if (!res.ok) { body.textContent = "一覧を取得できませんでした。"; return; }
      const data = await res.json();
      const items = (data && data.items) || [];
      if (!items.length) {
        body.textContent = (data && data.empty_note) || "現在、表示できる項目はありません。";
        return;
      }
      body.innerHTML = items.map(function (item) {
        var line = escHtml(item.statement || item.target_id);
        var meta = [];
        // IK-1059: 学習者の語（「台帳」「記帳」を出さない — 正本は label_vocab.ATLAS_LEARNER_WORDING）。
        // 第 25 周 第 10 波: 行の札を見出し（「検証の記録がない前提」）と同じ語に揃える。
        if (item.scope_count_is_zero) meta.push("検証の記録なし");
        else meta.push("記録された条件あり");
        // IK-1121: 提案の進み具合の語はサーバの verification_proposal_label（正本 label_vocab）。
        if (item.has_verification_proposal) meta.push(item.verification_proposal_label || "検証提案あり");
        return '<div style="padding:6px 0;border-bottom:1px dashed var(--color-border,#eee)">' + line +
          '<div style="color:var(--color-text-tertiary);font-size:11px;margin-top:2px">' +
          escHtml(meta.join(" ・ ")) + '</div></div>';
      }).join("") +
        // IK-0933: 導出の手順（前提ではない）を外したことの事実文（サーバの population_note）。
        ((data && data.population_note)
          ? '<div style="color:var(--color-text-tertiary);font-size:11px;margin-top:4px" data-lx-population-note="1">' +
            escHtml(data.population_note) + '</div>'
          : "");
    } catch (_) {
      body.textContent = "一覧を取得できませんでした。";
    }
  }

  // 全体格バナー用の小アイコン（tier色の丸＋!）。
  function lxTierIcon(tier) {
    var col = tier === "approved" ? "var(--lx-approved)" : tier === "source" ? "var(--lx-source)" : "var(--lx-oos)";
    return '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" style="flex:0 0 auto">' +
      '<circle cx="8" cy="8" r="7" stroke="' + col + '" stroke-width="1.4"/>' +
      '<path d="M8 4.5v4.5M8 11.2h.01" stroke="' + col + '" stroke-width="1.6" stroke-linecap="round"/></svg>';
  }

  // ============ 問いの軌跡（資産化レイヤー）— 進捗タブで使用 ============
  // 表示・「解決済みにする」は interest_traces の実データ（Stage 3）。
  // 第 23 周（第 3 波）: 表示名の正本はサーバの t.kind_label。これは旧サーバ向けの縮退表。
  var TRACE_KIND_LABEL = { question: "問い", detour: "寄り道", misconception: "訂正あり", raw: "記録", tension: "違和感" };
  var TRACE_KIND_CLS = { question: "q", detour: "detour", misconception: "mis", raw: "q", tension: "q" };
  var STATUS_META = {
    open: { label: "未解決", cls: "open" },
    revisited: { label: "再訪推奨", cls: "revisit" },
    resolved: { label: "解決済み", cls: "resolved" },
    articulated: { label: "言語化済み", cls: "open" },
    connected: { label: "接続済み", cls: "resolved" },
    abstracted: { label: "抽象化済み", cls: "resolved" },
  };

  // 違和感ダイジェストカード（TensionMiningAgent Stage 2）。
  // 会話中の割り込み表示はしない: セッション末尾または次回ログイン時に控えめに1枚だけ。
  // 件数バッジ・ランキング化はしない（P7）。
  function renderTensionDigestCard() {
    var digest = state.tensionDigest;
    if (!digest) return ""; // 未ロード（読み込み中）は何も出さない
    // G3: 通信エラーと「候補ゼロ」を区別する。デフォードで隠している間は静かにしておく
    // （押し付けない。P7）— 候補が本当に無いときだけ理由を一行添える。
    if (digest._error) {
      return '<div class="lx-digest-empty">引っかかりの候補を取得できませんでした。</div>';
    }
    var items = Array.isArray(digest.items) ? digest.items : [];
    if (items.length === 0) {
      return '<div class="lx-digest-empty">引っかかりの候補はまだありません。学習が進むと表示されることがあります。</div>';
    }
    var item = null;
    for (var i = 0; i < items.length; i++) {
      if (!state.tensionDeferred[items[i].trace_id]) { item = items[i]; break; }
    }
    if (!item) return "";
    var html = '<div class="lx-revisit lx-tension" data-tension-card="' + escHtml(item.trace_id) + '">';
    html += '<div class="k">引っかかりの気配' + (item.context_label ? ' · ' + escHtml(item.context_label) : '') + '</div>';
    html += '<div class="h">今日の会話で、こんな引っかかりがあったかもしれません</div>';
    html += '<div class="s">『' + escHtml(item.evidence_quote || "") + '』' +
      (item.paraphrase ? '——' + escHtml(item.paraphrase) : '') + '</div>';
    html += '<div class="lx-trace-actions" style="margin-top:8px">';
    html += '<button class="lx-ghost" data-tension-confirm="' + escHtml(item.trace_id) + '">そう、これ</button>';
    html += '<button class="lx-ghost secondary" data-tension-dismiss="' + escHtml(item.trace_id) + '">違う</button>';
    html += '<button class="lx-ghost secondary" data-tension-defer="' + escHtml(item.trace_id) + '">あとで</button>';
    html += '</div></div>';
    return html;
  }

  // 帰属候補の確認カード:「この疑問は◯◯についてでしたか？」（確定は本人のみ。P1）。
  // 様相チップをタップするとその doubt_type で訂正確定できる（自己説明の入口。方法C と連続）。
  function renderAnchorDigestCard() {
    var digest = state.anchorDigest;
    if (!digest) return ""; // 未ロード（読み込み中）は何も出さない
    // 直前の確定・却下に対するサーバの事実文（IK-0411）。カードが消えても何が起きたかを残す。
    var noticeHtml = state.anchorNotice
      ? '<div class="lx-digest-notice">' + escHtml(state.anchorNotice) + '</div>'
      : "";
    if (digest._error) {
      return noticeHtml + '<div class="lx-digest-empty">問いの帰属候補を取得できませんでした。</div>';
    }
    var items = Array.isArray(digest.items) ? digest.items : [];
    if (items.length === 0) {
      return noticeHtml + '<div class="lx-digest-empty">確認できる問いの候補はまだありません。学習が進むと表示されることがあります。</div>';
    }
    var item = null;
    for (var i = 0; i < items.length; i++) {
      if (!state.anchorDeferred[items[i].trace_id]) { item = items[i]; break; }
    }
    if (!item) return noticeHtml;
    var tid = escHtml(item.trace_id);
    var html = noticeHtml + '<div class="lx-revisit lx-anchor" data-anchor-card="' + tid + '">';
    html += '<div class="k">疑問の在り処' + (item.context_label ? ' · ' + escHtml(item.context_label) : '') + '</div>';
    html += '<div class="h">この疑問は「' + escHtml(item.anchor_label || item.anchor_type_label || "") +
      '」の<b>' + escHtml(item.doubt_type_label || "") + '</b>についてでしたか？</div>';
    html += '<div class="s">『' + escHtml(item.question_text || "") + '』</div>';
    html += '<div class="lx-trace-actions" style="margin-top:8px">';
    html += '<button class="lx-ghost" data-anchor-confirm="' + tid + '">そう、これ</button>';
    html += '<button class="lx-ghost secondary" data-anchor-dismiss="' + tid + '">違う</button>';
    html += '<button class="lx-ghost secondary" data-anchor-defer="' + tid + '">あとで</button>';
    html += '</div>';
    // 様相の訂正チップ（提案と違う様相ならタップで訂正確定）
    html += '<div class="lx-trace-actions" style="margin-top:6px;flex-wrap:wrap">';
    ANCHOR_DOUBT_OPTIONS.forEach(function (o) {
      if (o.doubt_type === item.doubt_type) return;
      html += '<button class="lx-ghost secondary" data-anchor-correct="' + tid +
        '" data-anchor-doubt="' + escHtml(o.doubt_type) + '">' + escHtml(o.label) + '</button>';
    });
    html += '</div></div>';
    return html;
  }

  function renderProblemTrails() {
    var data = state.interestTraces;
    var html = '<div class="progress-head" style="margin:18px 0 8px"><h3 style="font-size:14px">問いの軌跡</h3></div>';

    // 違和感ダイジェスト（候補は本人の確定までダイジェスト経由でのみ提示する）
    html += renderTensionDigestCard();
    // 帰属候補の確認カード（llm_candidate は本人の確定までここでのみ提示する。P1）
    html += renderAnchorDigestCard();

    if (!data) {
      html += '<p class="lx-note" style="margin-top:0">読み込み中…</p>';
      return html;
    }
    var traces = Array.isArray(data.traces) ? data.traces : [];

    // 再訪のころ合いカード（DecayPolicy の入口）
    var cue = data.revisit_cue;
    if (cue) {
      html += '<div class="lx-revisit"><div class="k">' + escHtml(cue.kind_label || "再訪のころ合い") + '</div>';
      html += '<div class="h">' + escHtml(cue.headline || "") + '</div>';
      html += '<div class="s">' + escHtml(cue.sub || "") + '</div></div>';
    }

    if (traces.length === 0) {
      html += '<p class="lx-note" style="margin-top:0">まだ記録された問いはありません。学習で生まれた問い・寄り道・訂正のあった回答がここに溜まります。</p>';
      return html;
    }

    // 種別フィルタ（消化リストではなく関心の地図として）
    var f = state.traceFilter || "all";
    function fbtn(key, label, colorVar) {
      var on = f === key;
      var dot = colorVar ? '<i style="background:' + colorVar + '"></i>' : "";
      return '<button class="lx-filter" aria-pressed="' + on + '" data-trace-filter="' + key + '">' + dot + label + '</button>';
    }
    html += '<div class="lx-filters">' +
      fbtn("all", "すべて", "") +
      fbtn("question", "問い", "var(--lx-kind-q)") +
      fbtn("detour", "寄り道", "var(--lx-kind-detour)") +
      fbtn("misconception", "訂正あり", "var(--lx-kind-mis)") + '</div>';

    // トレース群（status を主役に）。「わたしの地図」との相互リンクのためコンテナに id を付与する
    // (Phase P-1: PersonalMap.annotateTrajectoryList / openTrajectory が data-trace-id を参照する)。
    html += '<div id="lx-trajectory-list">';
    traces.forEach(function (t) {
      if (f !== "all" && t.kind !== f) return;
      var kc = TRACE_KIND_CLS[t.kind] || "q";
      var sm = STATUS_META[t.status] || { label: t.status || "", cls: "open" };
      // data-map-excluded: 「わたしの地図」に反映しない設定の有無（Phase P-3 §6）。
      // PersonalMap.annotateTrajectoryList がこの属性を見て「地図に戻す」チップを付ける。
      html += '<div class="lx-trace ' + kc + '" data-trace-id="' + escHtml(t.id || "") +
        '" data-map-excluded="' + (t.map_excluded ? "1" : "0") + '"><div class="lx-rail"></div><div class="lx-trace-body">';
      html += '<div class="lx-trace-top"><span class="lx-kind-tag">' + escHtml(t.kind_label || TRACE_KIND_LABEL[t.kind] || "記録") + '</span>';
      html += '<span class="lx-status-tag ' + sm.cls + '">' + escHtml(sm.label) + '</span></div>';
      html += '<div class="lx-trace-text">' + escHtml(t.text || "") + '</div>';
      if (t.context_label) html += '<div class="lx-trace-ctx">' + escHtml(t.context_label) + '</div>';
      // 構造帰属チップ: 「どこに・どう引っかかったか」（確定済みのみサーバが返す）
      if (t.structure_anchor && (t.structure_anchor.anchor_label || t.structure_anchor.doubt_type_label)) {
        html += '<div class="lx-trace-ctx" style="margin-top:2px">📍 ' +
          escHtml(t.structure_anchor.anchor_label || t.structure_anchor.anchor_type_label || "") +
          (t.structure_anchor.doubt_type !== "unclassified"
            ? ' · ' + escHtml(t.structure_anchor.doubt_type_label || "") : '') +
          '</div>';
      }
      // アクション。「この問いに戻る」「解決済みにする」は実データ配線済み（Stage 3）。
      if (t.status !== "resolved") {
        html += '<div class="lx-trace-actions">';
        html += '<button class="lx-ghost" data-trace-return="' + escHtml(t.text || "") + '" data-trace-msg="' + escHtml(t.message_id || "") + '">この問いに戻る</button>';
        html += '<button class="lx-ghost secondary" data-trace-resolve="' + escHtml(t.id || "") + '">解決済みにする</button>';
        // Internalization Prompt: 「なぜ自分に重要か」を言語化させ payload に保存（内発的動機の支援）。
        html += '<button class="lx-ghost secondary" data-trace-why="' + escHtml(t.id || "") + '">なぜ気になった？</button>';
        html += '</div>';
      }
      html += '</div></div>';
    });
    html += '</div>';
    return html;
  }

  // 進捗タブに再訪推奨ドット・違和感/帰属候補の気づきドットを点す（タブ見出し）。
  function updateProgressTabDot() {
    var btn = document.querySelector('#tabBar button[data-tab="progress"]');
    if (!btn) return;
    var data = state.interestTraces;
    var hasRevisit = !!(data && Array.isArray(data.traces) &&
      data.traces.some(function (t) { return t.status === "revisited"; }));
    var dot = btn.querySelector(".lx-tab-dot");
    if (hasRevisit && !dot) {
      btn.insertAdjacentHTML("beforeend", '<span class="lx-tab-dot" title="再訪推奨あり"></span>');
    } else if (!hasRevisit && dot) {
      dot.remove();
    }

    // G4-T: 違和感/帰属候補ダイジェストに本人未確定の候補があるときも、既存の再訪推奨
    // ドットとは区別できる表示で気づけるようにする（件数は出さない・押し付けない）。
    var tensionItems = (state.tensionDigest && Array.isArray(state.tensionDigest.items)) ? state.tensionDigest.items : [];
    var anchorItems = (state.anchorDigest && Array.isArray(state.anchorDigest.items)) ? state.anchorDigest.items : [];
    var hasDigestCandidate =
      tensionItems.some(function (i) { return !state.tensionDeferred[i.trace_id]; }) ||
      anchorItems.some(function (i) { return !state.anchorDeferred[i.trace_id]; });
    var hintDot = btn.querySelector(".lx-tab-dot-hint");
    if (hasDigestCandidate && !hintDot) {
      btn.insertAdjacentHTML(
        "beforeend",
        '<span class="lx-tab-dot-hint" title="確認できる引っかかり・問いの候補があります"></span>'
      );
    } else if (!hasDigestCandidate && hintDot) {
      hintDot.remove();
    }
  }

  // P2: コース切替後の遅延応答を破棄する（cid を開始時に保持し、state へ反映する直前・
  // renderProgressTab/updateProgressTabDot を呼ぶ直前に courseId 一致を確認する）。
  async function loadInterestTraces() {
    if (!state.courseId) return;
    var cid = state.courseId;
    state.interestTraces = {}; // 多重ロード防止のプレースホルダ
    try {
      var res = await apiFetch(
        "/learning/courses/" + cid + "/interest-traces" +
        (state.currentTopicId ? "?topic_id=" + encodeURIComponent(state.currentTopicId) : "")
      );
      var traces = res.ok ? await res.json() : { traces: [] };
    } catch (_) {
      traces = { traces: [] };
    }
    if (state.courseId !== cid) return; // 遅延応答ガード: state 反映・再描画を破棄
    state.interestTraces = traces;
    // 違和感ダイジェスト（次回ログイン時の提示。会話への割り込みはしない）
    if (state.tensionDigest === null) {
      await loadTensionDigest();
    }
    if (state.courseId !== cid) return;
    // 帰属候補ダイジェスト（同上。確認カードは進捗タブでのみ提示する）
    if (state.anchorDigest === null) {
      await loadAnchorDigest();
    }
    if (state.courseId !== cid) return;
    renderProgressTab();
    updateProgressTabDot();
  }

  // Phase P-1: 「わたしの地図」からの遷移先（PersonalMap.init の openTrajectory）。
  // 進捗タブへ切替 → 軌跡が未ロードならロード → 該当アイテムへスクロールし一時ハイライト
  // (jumpToChatMessage と同じ mg-highlight の一時強調パターンを流用)。
  async function openTrajectory(traceId) {
    if (!traceId) return;
    var progressBtn = document.querySelector('#tabBar button[data-tab="progress"]');
    if (progressBtn && !progressBtn.classList.contains("on")) progressBtn.click();
    if (state.interestTraces === null) {
      await loadInterestTraces();
    }
    var target = document.querySelector('[data-trace-id="' + traceId + '"]');
    if (!target) return;
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    target.classList.add("mg-highlight");
    setTimeout(function () { target.classList.remove("mg-highlight"); }, 2400);
  }

  // ── Topic Navigation ───────────────────────────────────────────────
  function _getOrderedTopics() {
    if (!state.course) return [];
    var topics = state.course.topics || [];
    var ordered = [];
    (state.course.chapters || []).forEach(function (ch, ci) {
      topics.filter(function (t) { return t.chapter_index === ci; }).forEach(function (t) {
        ordered.push(t);
      });
    });
    return ordered;
  }

  function getNextTopic() {
    if (!state.currentTopicId) return null;
    var ordered = _getOrderedTopics();
    var idx = ordered.findIndex(function (t) { return t.id === state.currentTopicId; });
    if (idx === -1 || idx >= ordered.length - 1) return null;
    return ordered[idx + 1];
  }

  // G1-4: 最終トピックでもボタンを消さず「確認して完了」を出す（コース完走時の完了体験）。
  function updateNextTopicBtn() {
    var btn = document.getElementById("next-topic-btn");
    if (!btn) return;
    // discuss モード（論文と話す）には順路の「次へ」概念がない。
    if (isDiscussMode()) {
      btn.style.display = "none";
      return;
    }
    if (!state.currentTopicId) {
      btn.style.display = "none";
      return;
    }
    var next = getNextTopic();
    btn.style.display = "";
    if (next) {
      btn.textContent = "確認して次へ";
      btn.title = "確認問題に回答して次のセクションへ進む: " + (next.title || "");
    } else {
      btn.textContent = "確認して完了";
      btn.title = "確認問題に回答してこのコースの学習を完了する";
    }
  }

  // ── Topic Material Fetch ──────────────────────────────────────────
  async function fetchTopicMaterial(courseId, topicId) {
    try {
      const res = await apiFetch("/learning/courses/" + courseId + "/topics/" + topicId + "/material");
      if (res.ok) {
        const data = await res.json();
        // IK-0375: トピック教材が未整備で PDF 由来チャンクへ縮退したときだけ、サーバが
        // 事実文 preparation_notice を返す。文言はサーバの正本をそのまま描く（ここに書き写さない）。
        return {
          chunks: data.chunks || [],
          notice: (typeof data.preparation_notice === "string" && data.preparation_notice) ? data.preparation_notice : null,
          documentId: (typeof data.document_id === "string" && data.document_id) ? data.document_id : null,
        };
      }
    } catch (err) {
      // ネットワークエラー時は空を返す（UIを壊さない）
    }
    return { chunks: [], notice: null, documentId: null };
  }

  // detour（寄り道）を終了し、元の学習パス（アンカー）へ復帰する。
  // どの入口（本文ボタン / 右ペイン / レクチャー）から呼ばれても挙動を一本化する。
  async function returnToLearningPath(targetTopicId) {
    // L2 非破壊リターン: 寄り道に入った時点の正確な位置（segment/scroll）を origin から読み、
    // 復帰後に同じ位置へ戻す。寄り道の会話は各トピック履歴に残るため破壊しない。
    var origin = Session.detourOrigin();
    Session.clearDetour();
    var dest = targetTopicId || Session.anchorTopicId();
    renderSidebar();
    renderRightPanel();
    if (dest) {
      await selectTopic(dest, { keepDetour: true });
      if (origin && (origin.segment_id || origin.scroll_offset)) {
        Session.restorePosition(origin);
      }
      // 分野の地図 (Issue F-2 導線3): 寄り道から戻った文脈で「地図で現在地を見る」
      // を提示する。開いたときは戻った位置をハイライトする (§3-4)。
      var destTopic = (state.course && state.course.topics || [])
        .find(function (t) { return t.id === dest; });
      if (window.AtlasCues && destTopic) {
        window.AtlasCues.showCue("detour_return", {
          container: document.getElementById("chat-area"),
          text: "寄り道から「" + destTopic.title + "」へ戻りました。",
          focusTopicId: destTopic.id,
          focusLabel: destTopic.title,
          highlight: true,
        });
      }
    }
  }

  // ── Topic Selection ────────────────────────────────────────────────
  // opts.keepDetour: true のとき detour 状態を維持する（復帰処理側で既に確定済みの場合）。
  // 既定（サイドツリーからの手動選択など）では detour を閉じて再アンカーする。
  async function selectTopic(topicId, opts) {
    opts = opts || {};
    // discuss モード（論文と話す）Phase 2: 着地画面トリガー②の判定用に、切替前の
    // 状態を記録しておく（実際の呼び出しは本関数末尾・遷移完了後。遷移自体はブロックしない）。
    var _discussLeaving = isDiscussMode() && topicId !== DISCUSS_TOPIC_ID;
    var _discussLeavingCourseId = state.courseId;
    // 機能2: トピック切替は教材区画の対象そのものが変わるため、直前の圧縮状態を
    // 持ち越さない。「本筋へ戻る」(#mode-bar) や本文内の同アクションボタンは
    // #chat-area/#mode-bar 内にあり自動復元の対象外クリックだが、ここへ来る時点で
    // 明示的に復元する（そうしないと新トピックの教材が畳まれたまま表示され続ける）。
    restoreMaterialRegion();
    if (!opts.keepDetour) {
      // 手動ナビゲーション = 再アンカー。開いている寄り道は閉じる。
      Session.clearDetour();
    }
    // レクチャー中に別トピックへ移ると、再生中セグメントが旧トピックのまま残り
    // 状態が割れる。手動切替時はレクチャーを終了してテキスト表示へ戻す。
    if (lectureState.active && !opts.keepLecture) {
      deactivateLecture();
    }
    state.currentTopicId = topicId;
    state.atlasNodeFreshForTurn = false; // FD-note 4: トピックを移ったら地図の「今の選択」を落とす
    state.chatMessages = [];
    state.editingMessageId = null; // 機能3: トピック切替で書き直し状態を解除
    hideEditIndicator();
    removeCheckReturnChip(); // 別トピックへ移ったら「確認問題に戻る」は事実でなくなる
    state.checkScaffoldActive = false; // トピックを移ったら壁打ちは終わり、通常チャットに戻る
    state.topicMaterial = [];
    state.topicMaterialNotice = null;
    state.topicMaterialDocumentId = null;
    // claim / equation 文脈（learner element context）のメモリキャッシュはトピック単位。
    // 教材が入れ替わると担体（教材内ジャンプの対象）も変わるため持ち越さない。
    clearMaterialElementContextCache();
    // P1: トピック切替で「直前の check 応答の course_completed」を持ち越さない。
    state.lastCheckCourseCompleted = false;
    // 確認問題の並置もトピック単位。別トピックへ移ったら持ち越さない。
    state.lastCheckReview = null;
    // 分野の地図 (gap3): course/topic の文脈を配線し、地図データを正しいカートリッジ・
    // 現在地で取得できるようにする (AtlasData / AtlasMinimap / AtlasCues が参照)。
    var _topicForAtlas = (state.course && (state.course.topics || []).find(function (t) {
      return t.id === topicId;
    })) || null;
    window.AtlasContext = {
      courseId: state.courseId || "",
      topicId: topicId || "",
      topicLabel: _topicForAtlas ? (_topicForAtlas.title || "") : "",
    };
    renderSidebar();
    applyDiscussLayout();
    renderChat();
    renderRightPanel();
    updateNextTopicBtn();
    refreshLectureAvailability();
    // 分野の地図 (Issue F-1): ミニマップはトピック遷移時に再取得する (ポーリングしない)
    if (window.AtlasMinimap) window.AtlasMinimap.refresh();
    // 再構成ループ (R層): トピックの文脈を配線する。自動割り込みはしない（本人が開く）。
    if (window.Reconstruction) window.Reconstruction.setContext(state.courseId || "", topicId || "");
    // 動かして確かめる（検証シミュレーション v1.1, §14.4）: トピックが変わったら閉じて文脈だけ配線する。
    if (window.SimulationLab) window.SimulationLab.setContext();

    if (state.courseId && topicId) {
      if (topicId === DISCUSS_TOPIC_ID) {
        // discuss モード（論文と話す, Phase 1）: 予約疑似トピックは実在しないため
        // 教材フェッチは行わない（教材区画は renderMaterialRegion のプレースホルダに委ねる）。
        // 履歴（discuss スレッド）は既存の loadChatHistory がそのまま取得できる。
        state.chatMessages = await loadChatHistory(state.courseId, topicId);
        renderChat();
      } else {
        // 教材チャンクとチャット履歴を並行取得
        const [material, history] = await Promise.all([
          fetchTopicMaterial(state.courseId, topicId),
          loadChatHistory(state.courseId, topicId),
        ]);
        state.topicMaterial = material.chunks;
        state.topicMaterialNotice = material.notice;
        state.topicMaterialDocumentId = material.documentId || null;
        state.chatMessages = history;
        renderChat();
      }
    }

    // discuss モード（論文と話す）Phase 2: 着地画面トリガー②（discuss → 通常トピック）。
    // 遷移はブロックしない — 切替が完了した後にオーバーレイとして提示する（設計 §3.5）。
    if (_discussLeaving && window.Discuss) {
      window.Discuss.maybeShowLanding(_discussLeavingCourseId, "topic_switch");
    }
  }

  // discuss モードへ入る。予約疑似トピック "_discussion" 経由で既存の selectTopic を
  // 流用する（サイドバー・モードバー・レクチャー終了・detour クリア等は共通処理のまま
  // 動く。教材フェッチだけ selectTopic 内部で discuss 用に分岐している）。
  function enterDiscussMode() {
    // 観測（discussion_entered）: 既に discuss 中の再クリックでは重複計上しない。
    if (!isDiscussMode()) sendDiscussMetric("discussion_entered", {});
    return selectTopic(DISCUSS_TOPIC_ID);
  }

  // discuss モードから順路（コースのトピック順）へ戻る。すでに通常トピック中なら
  // 現在のトピックを維持する（何もしない）。
  function _defaultSequentialTopicId() {
    if (!state.course) return null;
    var topics = state.course.topics || [];
    var inProgress = topics.find(function (t) { return t.status === "in_progress"; });
    if (inProgress) return inProgress.id;
    return topics.length > 0 ? topics[0].id : null;
  }

  function goToSequentialLearning() {
    if (!state.course || !isDiscussMode()) return;
    var target = _defaultSequentialTopicId();
    if (target) selectTopic(target);
  }

  // discuss レイアウトが最後に「新着メッセージで要点ストリップへ畳んだ」時点の会話の
  // 指紋（件数 + 末尾メッセージ id）。renderChat はアンカープロンプトのタップ・編集
  // 状態の変化などメッセージが増えない場面でも呼ばれるため、毎回畳むと学習者が手動で
  // 開いた「論文の要点」が新着なしに閉じてしまう（§9.7-3 は「新しいメッセージが
  // 来るたびに」畳む仕様）。
  var _discussCollapseKey = "";

  function _discussChatFingerprint() {
    var msgs = state.chatMessages || [];
    var last = msgs.length ? (msgs[msgs.length - 1].id || "") : "";
    return msgs.length + ":" + last;
  }

  // discuss モード（論文と話す）の会話ファースト・レイアウト適用。
  // `.app` への discuss-on / discuss-chat-active の付与だけをここに一本化し、
  // 実際の表示切替（サイドバー折りたたみ・教材区画の折り返し等）は CSS 側の責務とする
  // （class 付与の判断をレンダー関数側にばらまかない）。
  function applyDiscussLayout() {
    var appEl = document.querySelector(".app");
    if (!appEl) return;
    var wasOn = appEl.classList.contains("discuss-on");
    var on = isDiscussMode();
    var hasChat = on && !!(state.chatMessages && state.chatMessages.length > 0);
    appEl.classList.toggle("discuss-on", on);
    appEl.classList.toggle("discuss-chat-active", hasChat);

    var region = document.getElementById("material-region");
    if (on) {
      if (region) {
        // 分割ハンドル/自動圧縮（機能2）が残した inline サイズ指定を捨て、
        // class ベースの CSS に表示を委ねる。
        region.style.height = "";
        region.style.maxHeight = "";
        region.style.flex = "";
        if (hasChat) {
          // 新着メッセージがあったときだけ要点ストリップへ再収縮させる（それ以外の
          // 再描画では、学習者が明示的に開いた状態を維持する）。
          var _key = _discussChatFingerprint();
          if (_key !== _discussCollapseKey) {
            _discussCollapseKey = _key;
            region.classList.remove("discuss-expanded");
          }
        }
      }
      // 自動圧縮サイクルは discuss レイアウトと無関係のため無効化し、世代を進めて
      // 進行中の restoreMaterialRegion 後始末（setTimeout）を無害化する。
      _matCollapse.active = false;
      _matCollapse.gen++;
    } else if (wasOn && region) {
      // discuss から離れるときは、ユーザーが保存した分割高さを復元する
      // （initSplitHandle と同じクランプ規約）。
      var mn = region.parentElement;
      var saved = parseInt(localStorage.getItem(SPLIT_STORAGE_KEY) || "", 10);
      if (saved > 0 && mn) {
        var max = Math.max(120, (mn.clientHeight || window.innerHeight) * 0.75);
        var px = Math.max(80, Math.min(saved, max));
        region.style.height = px + "px";
        region.style.maxHeight = "none";
        region.style.flex = "0 1 auto";
      }
      region.classList.remove("discuss-expanded");
    }
    if (!on) _discussCollapseKey = "";

    // discuss 中はハンズフリー音声会話を無効化する（DM1 / 設計 §6.4: 音声版 discuss は
    // Phase 3 の非スコープ）。モード切替・トピック遷移・会話描画のすべてがこの関数を
    // 通るので、有効/無効の反映も進行中セッションの終了もここ1箇所で足りる。
    updateVoiceAvailability();

    var tbtn = document.getElementById("discuss-opening-toggle");
    if (tbtn) {
      var expanded = !!(region && region.classList.contains("discuss-expanded"));
      tbtn.hidden = !hasChat;
      tbtn.setAttribute("aria-expanded", expanded ? "true" : "false");
      tbtn.textContent = expanded ? "たたむ" : "開く";
    }
  }

  // discuss 教材区画（開幕カード）の開閉トグル。discuss モード以外では何もしない。
  function toggleDiscussOpening() {
    if (!isDiscussMode()) return;
    var region = document.getElementById("material-region");
    if (!region) return;
    region.classList.toggle("discuss-expanded");
    var tbtn = document.getElementById("discuss-opening-toggle");
    if (tbtn) {
      var expanded = region.classList.contains("discuss-expanded");
      tbtn.setAttribute("aria-expanded", expanded ? "true" : "false");
      tbtn.textContent = expanded ? "たたむ" : "開く";
    }
  }

  // discuss モードの教材区画プレースホルダ（Phase 1）。Phase 2 で開幕画面（中心命題・
  // 理論のバックボーン・最初の一手）に置き換わる前提の、素直な事実文カード。
  // 煽り文句・数値・「自由に何でも」的な誇大表現は書かない（設計 DM6）。
  function renderDiscussPlaceholder() {
    return (
      '<div class="discuss-placeholder">' +
      '<div class="discuss-placeholder-hd">この論文と議論する</div>' +
      '<p class="discuss-placeholder-body">' +
      "このコースのソース論文と、その周辺の資料を相手に、順番に縛られず議論できます。" +
      "回答の根拠（教材由来か、AIの一般知識か）は各回答に表示されます。" +
      "</p>" +
      "</div>"
    );
  }

  // discuss モードのチャット欄・初回表示（履歴が空のときのみ）。前提知識確認の
  // ボタンは通常トピック用のため出さない。
  function _renderDiscussInitialGreeting() {
    return (
      '<div class="mg ai">' +
      "この論文について、気になるところから話しかけてください。" +
      "</div>"
    );
  }

  // 入力欄上部の discuss バー（スコープ切替）の表示切替。
  // 選択状態そのものが出所の正直さの UI になる（設計 DM1）。
  // 「もっと自由に話す」リンクはサイドバー二枚看板と完全重複のため削除済み（§3.5）。
  function renderDiscussBar() {
    var bar = document.getElementById("discuss-bar");
    var discuss = !!state.course && !!state.currentTopicId && isDiscussMode();
    if (bar) bar.hidden = !discuss;
    if (bar) {
      var scope = state.discussScope || "course_sources";
      bar.querySelectorAll("[data-discuss-scope]").forEach(function (b) {
        b.classList.toggle("active", b.getAttribute("data-discuss-scope") === scope);
      });
    }
  }

  // discuss UI（スコープ切替）の配線。一度だけ登録する。
  function initDiscussUI() {
    var scopeToggle = document.getElementById("discuss-scope-toggle");
    if (scopeToggle) {
      scopeToggle.querySelectorAll("[data-discuss-scope]").forEach(function (b) {
        b.addEventListener("click", function () {
          var _prevScope = state.discussScope;
          state.discussScope = this.getAttribute("data-discuss-scope") || "course_sources";
          if (state.discussScope !== _prevScope) {
            sendDiscussMetric("scope_switched", { scope: state.discussScope });
          }
          renderDiscussBar();
        });
      });
    }
    // Phase 2 着地画面トリガー①（明示終了）。
    var endBtn = document.getElementById("discuss-end-btn");
    if (endBtn) {
      endBtn.addEventListener("click", function () {
        if (window.Discuss) window.Discuss.maybeShowLanding(state.courseId, "explicit");
      });
    }
    // 理解サイクル Phase 1（精読モード, §4.3/§5.3）: トグルは表示専用の状態を
    // 切り替えるだけ（DB非変更・非LLM）。効果は discuss 開幕の「予想してから開く」
    // の既定表示だけ（UC1: 既定レンダリングは変えない）。
    var precisionToggle = document.getElementById("cycle-precision-toggle");
    if (precisionToggle) {
      precisionToggle.setAttribute("aria-pressed", isPrecisionReadingOn() ? "true" : "false");
      precisionToggle.addEventListener("click", function () {
        var next = !isPrecisionReadingOn();
        setPrecisionReadingOn(next);
        this.setAttribute("aria-pressed", next ? "true" : "false");
        // 第 23 波 F3: 押した直後に状態と次に変わることを1行で返す（画面が何も変わらない
        // まま ON/OFF の効果が分からない、をなくす）。
        var fact = document.getElementById("cycle-precision-fact");
        if (fact) {
          fact.textContent = next ? PRECISION_FACT_ON : PRECISION_FACT_OFF;
          fact.hidden = false;
        }
        // 開幕を表示中なら、いまの設定で描き直す（ON なら予想の欄が開く）。
        if (window.Discuss && typeof window.Discuss.renderOpening === "function" && isDiscussMode()) {
          var mb = document.getElementById("material-body");
          if (mb) window.Discuss.renderOpening(mb, state.courseId);
        }
      });
    }
  }

  function getCheckQuestionForCurrentTopic() {
    var topic = getCurrentTopic();
    var fallback = { question: "このセクションの要点を自分の言葉で説明してください。", model_answer: "", answer_requirements: [], explanation: "" };
    if (!topic) return fallback;
    var questions = topic.check_questions || topic.assessment_prompts || [];
    if (questions.length > 0) return normalizeCheckQuestion(questions[0]);
    if (topic.learning_objectives && topic.learning_objectives.length > 0) {
      return { question: "次の学習目標を説明してください: " + topic.learning_objectives[0], model_answer: "", answer_requirements: [], explanation: "" };
    }
    return fallback;
  }

  function normalizeCheckQuestion(item) {
    if (typeof item === "string") {
      return { question: item, model_answer: "", answer_requirements: [], explanation: "" };
    }
    item = item || {};
    return {
      question: item.question || item.text || "このセクションの要点を自分の言葉で説明してください。",
      model_answer: item.model_answer || item.answer || "",
      answer_requirements: Array.isArray(item.answer_requirements || item.required_elements)
        ? (item.answer_requirements || item.required_elements)
        : [],
      explanation: item.explanation || item.rationale || "",
    };
  }

  // 分野の地図 (Issue F-2 導線1・2): トピック完了直後の「見晴らしの瞬間」。
  // 完了が章の最後のトピックなら章末 (chapter_end)、それ以外は topic_complete。
  // カードの提示に留め、地図を自動で開かない。抑制ルールは AtlasCues 側が持つ。
  function showAtlasCueAfterAdvance(completedTopic, nextTopic) {
    if (!window.AtlasCues || !completedTopic) return;
    var crossedChapter = nextTopic &&
      completedTopic.chapter_index !== nextTopic.chapter_index;
    var chapters = (state.course && state.course.chapters) || [];
    var chapterTitle = (chapters[completedTopic.chapter_index] || {}).title || "";
    window.AtlasCues.showCue(crossedChapter ? "chapter_end" : "topic_complete", {
      container: document.getElementById("chat-area"),
      text: crossedChapter
        ? "章「" + (chapterTitle || completedTopic.title) + "」を終えました。"
        : "「" + completedTopic.title + "」を確認しました。",
      // gap2: focus はサーバ側 (binding) 解決を優先する。id を渡し、title はラベル縮退用。
      focusTopicId: completedTopic.id,
      focusLabel: completedTopic.title,
    });
  }

  // 是正 F1（六つのレンズ 01_learner 提案2 / 05_ai 提案1）: 確認問題は AI が合否を
  // 決めるゲートではなく、「要件との並置 → 解答例・解説の開示 → 本人の自己確認」に
  // 分解されている。AI 応答に合否は無く、トピックを確認済みにするのは本人の3択だけ。
  // 数値・スコア・祝祭演出は出さない。
  var CHECK_ADVISORY_NOTE = "AI が並べた観点です（合否の判定ではありません）。";
  var CHECK_SELFCHECK_STATUS_LABELS = {
    covered: "触れられているようです",
    not_mentioned: "見当たらないようです",
    unclear: "読み取れませんでした",
  };

  function checkObservationsHtml(observations) {
    if (!observations || !observations.length) return "";
    var html = '<ul class="check-observations">';
    observations.forEach(function (o) {
      var status = o && o.status ? String(o.status) : "unclear";
      var label = CHECK_SELFCHECK_STATUS_LABELS[status] || CHECK_SELFCHECK_STATUS_LABELS.unclear;
      html += '<li class="check-obs ' + escHtml(status) + '">' +
        (o.requirement ? '<span class="check-obs-req">' + escHtml(o.requirement) + '</span>' : "") +
        '<span class="check-obs-status">' + escHtml(label) + '</span>' +
        (o.statement ? '<span class="check-obs-note">' + escHtml(o.statement) + '</span>' : "") +
        '</li>';
    });
    return html + '</ul>';
  }

  // 自己確認（1タップ・非LLM）。R層の再構成カード（reconstruction.js）と同型の問いかけ・
  // ラベルにそろえる。ここには機械判定が無いので3つめだけ「観点がおかしい」にする。
  // IK-0399: トピックを確認済みにするのは「合っていた」だけ（サーバの
  // ``check_review.SELF_CHECK_ADVANCING``）。完了したかどうかはクライアントで推測せず、
  // 応答の ``topic_completed`` をそのまま使う。「違っていた」は完了にならないので、
  // サーバの事実文（``notice``）を出したうえで3択を残し、書き直して確かめ直せるようにする。
  function checkSelfCheckHtml(review) {
    if (review.topicCompleted && review.selfCheck === "agreed") {
      return '<div class="check-selfcheck" id="check-selfcheck">' +
        '<div class="check-selfcheck-done">この確認を終えた記録を残しました' +
        '（正誤の記録ではありません）。</div></div>';
    }
    var wrongNote = review.selfCheck === "verdict_wrong"
      ? '<div class="check-selfcheck-done">観点がおかしいという申告を受け取りました。' +
        '先へ進むかどうかは、下の3つからいつでも選べます。</div>'
      : "";
    // サーバの事実文の置き場。本文は applyCheckReviewState が textContent で入れる。
    var noticeSlot = review.selfCheckNotice
      ? '<div class="check-selfcheck-notice" id="check-selfcheck-notice"></div>'
      : "";
    return '<div class="check-selfcheck" id="check-selfcheck">' +
      wrongNote +
      noticeSlot +
      '<div class="check-selfcheck-q">あなたの見立てはどうでしたか？</div>' +
      '<div class="check-selfcheck-btns">' +
        '<button type="button" class="check-sc" data-sc="agreed">合っていた</button>' +
        '<button type="button" class="check-sc" data-sc="disagreed">違っていた</button>' +
        '<button type="button" class="check-sc" data-sc="verdict_wrong">観点がおかしい</button>' +
      '</div>' +
      '<div class="check-selfcheck-note">「合っていた」を選ぶと、このトピックの確認を終えた' +
      '記録になります。「違っていた」「観点がおかしい」は申告として残り、トピックは' +
      'まだ完了になりません。</div>' +
      '</div>';
  }

  function applyCheckReviewState(review) {
    if (!review) return;
    var answerEl = document.getElementById("check-answer");
    if (answerEl) {
      // 提出した回答は残す。書き換えて再回答（REVISE）できるよう readOnly にしない。
      answerEl.value = review.answer || "";
      answerEl.readOnly = false;
    }
    var feedbackEl = document.getElementById("check-feedback");
    if (feedbackEl) {
      var html = '<div class="check-advisory">' + escHtml(CHECK_ADVISORY_NOTE) + '</div>';
      (review.statements || []).forEach(function (s) {
        html += '<p class="check-statement">' + escHtml(s) + '</p>';
      });
      html += checkObservationsHtml(review.observations);
      if (review.answer_requirements && review.answer_requirements.length) {
        html += '<div class="check-model-answer"><span>回答に必要な要素</span><ul>' +
          review.answer_requirements.map(function (r) {
            return '<li>' + escHtml(r) + '</li>';
          }).join("") + '</ul></div>';
      }
      // 解答例・解説（REVEAL）は本人が開くまで畳んでおく。
      if (review.model_answer || review.explanation) {
        html += '<details class="check-reveal"><summary>解答例と解説を読む</summary>' +
          (review.model_answer ? '<div class="check-model-answer"><span>解答例</span>' + escHtml(review.model_answer) + '</div>' : "") +
          (review.explanation ? '<div class="check-model-answer"><span>解説</span>' + escHtml(review.explanation) + '</div>' : "") +
          '</details>';
      }
      html += checkSelfCheckHtml(review);
      feedbackEl.innerHTML = html;
      feedbackEl.className = "check-feedback advisory";
      var noticeEl = document.getElementById("check-selfcheck-notice");
      if (noticeEl) noticeEl.textContent = review.selfCheckNotice || "";
    }
    var selfCheckEl = document.getElementById("check-selfcheck");
    if (selfCheckEl) {
      Array.prototype.forEach.call(selfCheckEl.querySelectorAll(".check-sc"), function (b) {
        b.addEventListener("click", function () {
          submitCheckSelfCheck(this.getAttribute("data-sc"));
        });
      });
    }
    var submitBtn = document.getElementById("check-submit");
    if (submitBtn) {
      submitBtn.disabled = false;
      if (review.topicCompleted) {
        // 本人が確認を終えたので、主ボタンは明示的な前進になる（自動遷移はしない）。
        submitBtn.textContent = getNextTopic() ? "次へ進む" : "確認を終える";
        submitBtn.setAttribute("data-advance", "true");
      } else {
        // まだ自己確認していない間は、書き直して再回答（REVISE）できる。
        submitBtn.textContent = "もう一度答える";
        submitBtn.removeAttribute("data-advance");
      }
    }
    // 確認を終えたあとに「今回は確認せず進む」は事実でなくなるので出口ごと取り除く。
    if (review.topicCompleted) {
      var skipBtn = document.getElementById("check-skip");
      if (skipBtn) skipBtn.remove();
    }
  }

  // 自己確認の送信。トピック完了を確定できるのはこの経路だけ（AI の応答では確定しない）。
  async function submitCheckSelfCheck(value) {
    var review = state.lastCheckReview;
    if (!review || !value) return;
    var selfCheckEl = document.getElementById("check-selfcheck");
    var btns = selfCheckEl ? selfCheckEl.querySelectorAll(".check-sc") : [];
    Array.prototype.forEach.call(btns, function (b) { b.disabled = true; });
    try {
      var res = await apiFetch(
        "/learning/courses/" + state.courseId + "/topics/" + state.currentTopicId + "/check/self-check",
        { method: "POST", body: JSON.stringify({ self_check: value }) }
      );
      if (!res.ok) throw new Error("self-check failed");
      var data = await res.json();
      state.lastCheckCourseCompleted = !!data.course_completed;
      review.selfCheck = value;
      // 完了はサーバの応答だけが決める（IK-0399: disagreed は完了にならない）。
      review.topicCompleted = !!data.topic_completed;
      review.selfCheckNotice = typeof data.notice === "string" ? data.notice : "";
      if (value === "agreed" && !review.topicCompleted && !review.selfCheckNotice) {
        // 記録に失敗した（サーバは 200 で topic_completed:false を返す）。終えたと言わない。
        review.selfCheckNotice = "確認を終えた記録を残せませんでした。もう一度お試しください。";
      }
      applyCheckReviewState(review);
    } catch (err) {
      Array.prototype.forEach.call(btns, function (b) { b.disabled = false; });
      var note = selfCheckEl ? selfCheckEl.querySelector(".check-selfcheck-note") : null;
      if (note) note.textContent = "記録できませんでした。もう一度お試しください。";
    }
  }

  function openCheckModal() {
    if (!state.currentTopicId || state.checkingUnderstanding) return;
    // G1-4: 最終トピック（次が無い）でも確認問題フローへ進み、確認後は完了カードへ繋ぐ。
    var existing = document.getElementById("check-overlay");
    if (existing) existing.remove();
    // 開き直しは他トピックの並置結果を持ち越さない（古い観点で議論メッセージを作らない）。
    if (state.lastCheckReview && state.lastCheckReview.topicId !== state.currentTopicId) {
      state.lastCheckReview = null;
    }
    // 確認問題に戻ってきたら壁打ちは終わり、通常チャットに復帰する。
    state.checkScaffoldActive = false;

    var topic = getCurrentTopic();
    var question = getCheckQuestionForCurrentTopic();
    var hasNextTopic = !!getNextTopic();
    var overlay = document.createElement("div");
    overlay.id = "check-overlay";
    overlay.className = "check-overlay";
    overlay.innerHTML =
      '<div class="check-box">' +
        '<div class="check-title">確認問題</div>' +
        '<div class="check-section">' + escHtml(topic ? topic.title : "") + '</div>' +
        '<div class="check-question">' + escHtml(question.question || "") + '</div>' +
        '<textarea id="check-answer" rows="5" placeholder="回答を入力してください"></textarea>' +
        '<div id="check-feedback" class="check-feedback"></div>' +
        '<div class="check-actions">' +
          '<button id="check-cancel" class="check-secondary">戻る</button>' +
          '<button id="check-discuss" class="check-secondary" data-ui-anchor="check.discuss">AIと議論して理解を深める</button>' +
          '<button id="check-submit" class="check-primary">回答する</button>' +
        '</div>' +
        // 確認せず進む出口。押し付けないための逃げ道なので、弱いリンク風・事実文のみ
        // （督促・警告色は出さない）。サーバ API は呼ばず痕跡も残さない。
        '<button id="check-skip" class="check-skip-link" data-ui-anchor="check.skip">' +
          (hasNextTopic ? "今回は確認せず次へ進む" : "今回は確認せず終える") +
        '</button>' +
      '</div>';
    document.body.appendChild(overlay);
    document.getElementById("check-cancel").addEventListener("click", function () {
      overlay.remove();
    });
    document.getElementById("check-submit").addEventListener("click", submitCheckAnswer);
    document.getElementById("check-skip").addEventListener("click", async function () {
      var skipCompleted = getCurrentTopic();
      var skipNext = getNextTopic();
      overlay.remove();
      if (skipNext) {
        // 確認していないので地図の cue（「〜を確認しました」）は出さない — 事実でなくなる。
        await selectTopic(skipNext.id);
      } else {
        if (lectureState.active) deactivateLecture();
        showCourseCompletionCard(skipCompleted, state.lastCheckCourseCompleted, { skipped: true });
      }
    });
    document.getElementById("check-discuss").addEventListener("click", async function () {
      var draftEl = document.getElementById("check-answer");
      var draft = draftEl ? draftEl.value.trim() : "";
      var review = state.lastCheckReview;
      // 回答を提出して並置（と解答例の開示）まで済んでいるか。済んでいれば答えは
      // すでに開示されているので、解答を伏せる壁打ちの拘束は目的を失う。
      var revealedCheck = !!(review && review.topicId === state.currentTopicId);
      // P4: 書きかけの回答と並置の観点を捨てず、そのまま議論の材料として持ち出す。
      var lines = [
        "確認問題「" + (question.question || "") + "」について、理解を深めたいので議論させてください。",
        "私の回答: " + (draft || "（まだ回答していません）"),
      ];
      if (review && review.statements && review.statements.length) {
        lines.push("並べて見えたこと: " + review.statements.join(" "));
      }
      if (review && review.answer_requirements && review.answer_requirements.length) {
        lines.push("回答に必要な要素: " + review.answer_requirements.join(" / "));
      }
      overlay.remove();
      if (revealedCheck) {
        // 開示後の深掘りは壁打ちにしない。通常のチャット（教材に基づく応答）で内容を深める。
        state.checkScaffoldActive = false;
        await sendMessage(lines.join("\n"));
      } else {
        // 壁打ちモードで送る: AI は解答そのものを示さず、回答に必要な構成要素を説明し、
        // 組み立ては学習者に委ねる（以降の追撃も state.checkScaffoldActive で継続する）。
        state.checkScaffoldActive = true;
        await sendMessage(lines.join("\n"), { check_scaffold: true });
      }
      showCheckReturnChip();
    });
    // 回答済みトピックで開き直したとき（議論から「確認問題に戻る」）は、白紙の
    // フォームに戻さず並置を再提示する（P4: 一度出した観点を消さない）。
    if (state.lastCheckReview && state.lastCheckReview.topicId === state.currentTopicId) {
      applyCheckReviewState(state.lastCheckReview);
    }
    var answer = document.getElementById("check-answer");
    if (answer) answer.focus();
  }

  // 「確認問題に戻る」チップ。AtlasCues の導線カードと同じく #chat-area へ後付けする
  // DOM なので、renderChat の再描画で消える（常に最新1枚・消えたら再掲しない）。
  function removeCheckReturnChip() {
    var chip = document.getElementById("check-return-chip");
    if (chip) chip.remove();
  }

  function showCheckReturnChip() {
    var ca = document.getElementById("chat-area");
    if (!ca) return;
    removeCheckReturnChip();
    var chip = document.createElement("button");
    chip.type = "button";
    chip.id = "check-return-chip";
    chip.className = "check-return-chip";
    chip.textContent = "確認問題に戻る";
    chip.addEventListener("click", function () {
      removeCheckReturnChip();
      openCheckModal();
    });
    ca.appendChild(chip);
    if (typeof ca.scrollTop === "number") ca.scrollTop = ca.scrollHeight;
  }

  async function submitCheckAnswer() {
    if (state.checkingUnderstanding) return;
    var answerEl = document.getElementById("check-answer");
    var feedbackEl = document.getElementById("check-feedback");
    var submitBtn = document.getElementById("check-submit");
    if (submitBtn && submitBtn.getAttribute("data-advance") === "true") {
      var directNext = getNextTopic();
      var directCompleted = getCurrentTopic();
      var directOverlay = document.getElementById("check-overlay");
      if (directOverlay) directOverlay.remove();
      // 前進は再アンカー（selectTopic 既定で detour を閉じ、レクチャー中なら終了する）。
      if (directNext) {
        await selectTopic(directNext.id);
        showAtlasCueAfterAdvance(directCompleted, directNext);
      } else {
        // G1-4: 最終トピックでは完了カードへ繋ぐ（次の案内が消えるだけで終わらせない）。
        // P1: このパスはサーバー応答を伴わないため、断定文言は直前の /check 応答が
        // 確認済みの course_completed（state.lastCheckCourseCompleted）でのみ出す。
        if (lectureState.active) deactivateLecture();
        showCourseCompletionCard(directCompleted, state.lastCheckCourseCompleted);
      }
      return;
    }
    var answer = answerEl ? answerEl.value.trim() : "";
    var question = getCheckQuestionForCurrentTopic();
    if (!answer) {
      if (feedbackEl) {
        feedbackEl.textContent = "回答を入力してください。";
        feedbackEl.className = "check-feedback fail";
      }
      return;
    }

    state.checkingUnderstanding = true;
    if (submitBtn) submitBtn.disabled = true;
    if (feedbackEl) {
      feedbackEl.textContent = "確認しています...";
      feedbackEl.className = "check-feedback";
    }
    try {
      var res = await apiFetch(
        "/learning/courses/" + state.courseId + "/topics/" + state.currentTopicId + "/check",
        {
          method: "POST",
          body: JSON.stringify({ question: question.question || "", check_question: question, answer: answer }),
        }
      );
      if (!res.ok) throw new Error("check failed");
      var data = await res.json();
      // P1: サーバー正本の完了状態を保持する（data-advance 経路が後で参照する）。
      state.lastCheckCourseCompleted = !!data.course_completed;
      // 是正 F1: 応答に合否は無い。並置（事実文・観点）と開示（解答例・解説）をその場に
      // 出し、先へ進むかどうかは本人の自己確認（3択）に委ねる。
      state.lastCheckReview = {
        topicId: state.currentTopicId,
        answer: answer,
        degraded: !!data.degraded,
        statements: Array.isArray(data.statements) ? data.statements : [],
        observations: Array.isArray(data.observations) ? data.observations : [],
        answer_requirements: Array.isArray(data.answer_requirements) ? data.answer_requirements : [],
        model_answer: data.model_answer || "",
        explanation: data.explanation || "",
        selfCheck: "",
        selfCheckNotice: "",
        // サーバーの現況（このトピックを以前に確認済みなら true）。/check が確定させる
        // ことはないので、未確認のトピックでは常に false で返ってくる。
        topicCompleted: !!data.topic_completed,
      };
      applyCheckReviewState(state.lastCheckReview);
    } catch (err) {
      if (feedbackEl) {
        feedbackEl.textContent = "確認に失敗しました。もう一度お試しください。";
        feedbackEl.className = "check-feedback fail";
      }
      if (submitBtn) submitBtn.disabled = false;
    } finally {
      state.checkingUnderstanding = false;
    }
  }

  // G1-4 / P1: コース完走時の完了カード。事実文のみ（数値・スコア・祝祭演出は出さない）で、
  // 他のコースへの導線とわたしの地図への導線を添える。
  // courseCompleted は呼び出し元が保持するサーバー正本の判定（/check レスポンスの
  // course_completed）。true のときだけ「全トピックを学習しました」と断定してよい。
  // falsy（未確認・不明を含む）なら fail-closed で縮退した事実文にする（途中を飛ばしても
  // 断定文言が出ないようにする）。
  // opts.skipped: 確認問題をスキップして最後まで来た場合。回答していないので
  // 「確認を終えた」系の断定はせず、その事実だけを言う（body の縮退文は共通）。
  function showCourseCompletionCard(completedTopic, courseCompleted, opts) {
    opts = opts || {};
    var existing = document.getElementById("course-complete-overlay");
    if (existing) existing.remove();
    var courseTitle = state.course ? (state.course.title || "") : "";
    var titleText = opts.skipped
      ? "最後のトピックまで進みました"
      : (courseCompleted ? "学習を完了しました" : "最後のトピックの確認を終えました");
    var bodyText = courseCompleted
      ? ('「' + escHtml(courseTitle) + '」の全トピックを学習しました。')
      : "まだ確認を終えていないトピックがあります。";
    var overlay = document.createElement("div");
    overlay.id = "course-complete-overlay";
    overlay.className = "check-overlay";
    overlay.innerHTML =
      '<div class="check-box">' +
        '<div class="check-title">' + escHtml(titleText) + '</div>' +
        '<div class="check-section">' + bodyText + '</div>' +
        (completedTopic && !opts.skipped
          ? '<div class="check-question">最後のトピック「' + escHtml(completedTopic.title || "") +
            '」の確認問題に回答しました。</div>'
          : "") +
        '<div class="check-actions" style="justify-content:flex-start;flex-wrap:wrap">' +
          '<button class="check-secondary" id="course-complete-other">他のコースを見る</button>' +
          '<button class="check-secondary" id="course-complete-map">わたしの地図を見る</button>' +
          '<button class="check-primary" id="course-complete-close">閉じる</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(overlay);
    var closeBtn = document.getElementById("course-complete-close");
    if (closeBtn) closeBtn.addEventListener("click", function () { overlay.remove(); });
    var otherBtn = document.getElementById("course-complete-other");
    if (otherBtn) {
      otherBtn.addEventListener("click", function () {
        overlay.remove();
        var select = document.getElementById("course-select");
        if (select) select.focus();
      });
    }
    var mapBtn = document.getElementById("course-complete-map");
    if (mapBtn) {
      mapBtn.addEventListener("click", function () {
        overlay.remove();
        if (window.PersonalMapHome) { state.personalMapSeen = true; window.PersonalMapHome.open(); }
      });
    }
  }

  // ── Send Message ───────────────────────────────────────────────────
  // §4-3 UI内コンテキストヘルプ: 送信時点の画面モードを判定する pure 関数。
  // 優先順は voice → lecture → chat（ハンズフリー音声会話中はレクチャー再生と
  // 同時に active になり得ないため voice を先に判定する）。typeof ガードは
  // voiceState/lectureState が本関数より後方（ファイル下部）で定義されるための
  // 防御で、Session.currentAnchor (:166) と同じパターンを踏襲する。
  function resolveScreenMode() {
    if (typeof voiceState !== "undefined" && voiceState.active) return "voice";
    if (typeof lectureState !== "undefined" && lectureState.active) return "lecture";
    return "chat";
  }

  // ── 画面文脈アダプター Phase 4（assistant_screen_adapter_design.md §11.2/§11.8）──
  //
  // AI 対話へ渡すのは**参照だけ**（SA1）: いま選んでいる要素の種別と ID・表示中トピック
  // とスライド・表示モード・画面に出ている ⚓ チップの ID と短い題名まで。描画された
  // 本文（チャンク text / display_text / summary / latex）も、選択した逐語
  // （selection_text — 従来どおり独立フィールドで送る）も、ここには入れない。
  // 解決はサーバ側が権限ゲート付きの学習者射影で行う（SA2）ので、参照が権限外・不在の
  // ときは静かに落とされ、送信の成否には影響しない。
  //
  // 材料はすべて既存のもの（state.topicMaterial の evidence_items / ラッチ / localStorage）で、
  // **DOM のテキストを読む処理を新規に書かない**（§11.9 の静的 grep で固定）。
  const SCREEN_CONTEXT_SCREEN = "learning";
  const SCREEN_CONTEXT_MAX_TITLE_CHARS = 40;
  const SCREEN_CONTEXT_MAX_ENTITIES = 20;
  // 画面文脈で名乗れる要素の種別（サーバの解決器が分岐に使う語彙）。
  const SCREEN_CONTEXT_ELEMENT_TYPES = ["component", "claim", "equation", "figure"];

  function screenContextTitle(text) {
    const value = String(text == null ? "" : text).trim();
    if (value.length <= SCREEN_CONTEXT_MAX_TITLE_CHARS) return value;
    return value.slice(0, SCREEN_CONTEXT_MAX_TITLE_CHARS);
  }

  // payload の element_type は structure_anchor 方法A の語彙（"formula" / "concept" /
  // "citation" …）で、component と claim の区別が落ちている。ラッチ元の kind
  // （data-evidence-ref の "kind:id" 前半）が分かるときはそちらを正とし、どちらでも
  // 判別できなければ**種別を名乗らない**（推測で埋めない）。
  function screenContextElementType(payload, latchKind) {
    const raw = String((payload && payload.element_type) || "");
    if (raw === "formula") return "equation";
    if (SCREEN_CONTEXT_ELEMENT_TYPES.indexOf(raw) >= 0) return raw;
    const kind = String(latchKind || "");
    if (kind === "formula") return "equation";
    if (SCREEN_CONTEXT_ELEMENT_TYPES.indexOf(kind) >= 0) return kind;
    return "";
  }

  // 画面に出ている ⚓ チップの参照（種別・ID・40字の題名）。供給元は
  // collectTopicComponentEvidence (:511) と同じ chunk.evidence_items で、新しい取得も
  // DOM 走査もしない。本文系フィールド（text / summary / latex / caption 本文）は載せない。
  function screenContextEntities() {
    const chunks = state.topicMaterial || [];
    const seen = {};
    const entities = [];
    // IK-1188: 出典カードに記帳のある台帳の一行を描いた対象（参照だけ・上限 3）を先に載せる（⚓ で 20 件が埋まっても落ちない）。
    _sourceCardLedgerRefs.slice(0, SOURCE_CARD_LEDGER_MAX_REFS).forEach(function (ref) {
      entities.push({ type: ref.type, id: ref.id, where: SOURCE_CARD_LEDGER_WHERE });
    });
    chunks.forEach(function (chunk) {
      ((chunk && chunk.evidence_items) || []).forEach(function (item) {
        if (entities.length >= SCREEN_CONTEXT_MAX_ENTITIES) return;
        if (!item || SCREEN_CONTEXT_ELEMENT_TYPES.indexOf(item.kind) < 0) return;
        const id = String(item.id || "");
        if (!id) return;
        const key = item.kind + ":" + id;
        if (seen[key]) return;
        seen[key] = true;
        entities.push({
          type: item.kind,
          id: id,
          title: screenContextTitle(item.title || item.label || item.caption || ""),
        });
      });
    });
    return entities;
  }

  // 送信ボディの optional フィールド screen_context を組む。例外は外に出さない
  // （組めなければ null を返し、サーバは None を無視する）。
  function getScreenContext(payload, latchKind) {
    try {
      const p = payload || {};
      const anchor = Session.currentAnchor() || {};
      let elementId = String(p.element_id || "");
      let openedType = "";
      let openedLabel = "";
      // 第 25 周 第 5 波（IK-0986）: 明示の要素が無い送信（音声・ラッチなし）でも、いま開いて
      // 表示中の部品の文脈があればその部品を選択として申告する（閉じていれば申告しない）。
      const opened = state.openContextElement;
      if (!elementId && opened && opened.pop && opened.pop.isConnected && !opened.pop.hidden &&
          window.getComputedStyle(opened.pop).display !== "none") {
        elementId = String(opened.element_id || "");
        openedType = String(opened.element_type || "");
        openedLabel = String(opened.element_label || "");
      }
      // 区画は「実際に区画を指しているとき」だけ申告する: ①「ここについて質問」の
      // 明示選択（selection_segment_id。サーバは既にこちらを信頼している）②レクチャー
      // 再生中の表示スライド。通常のチャットでは currentAnchor().segment_id が常に 0 を
      // 返すため、そのまま載せると kind が永遠に "segment" になる（嘘になる）。
      let segmentId = "";
      if (p.selection_segment_id !== undefined && p.selection_segment_id !== null) {
        segmentId = String(p.selection_segment_id);
      } else if (resolveScreenMode() === "lecture" &&
                 anchor.segment_id !== undefined && anchor.segment_id !== null) {
        segmentId = String(anchor.segment_id);
      }
      const elementType = screenContextElementType(p, latchKind) || openedType;
      const selection = {
        course_id: String(state.courseId || ""),
        topic_id: String(state.currentTopicId || ""),
        kind: elementId ? "element" : (segmentId ? "segment" : "topic"),
      };
      if (segmentId) selection.segment_id = segmentId;
      if (elementId) selection.element_id = elementId;
      if (elementType) selection.element_type = elementType;
      // IK-1064: 選んだ要素の名前（ラッチの名前 → 開いている部品の名前）。分類器が「この部品」を解決する。
      // 第 25 周 第 11 波（製品頭脳 B 4330）: 明示の要素が開いている部品と同じなら、その名前を使う。
      if (!openedLabel && opened && String(p.element_id || "") &&
          String(opened.element_id || "") === String(p.element_id || "")) {
        openedLabel = String(opened.element_label || "");
      }
      const elementLabel = String(p.element_label || "") ||
        ((!String(p.element_id || "") || String(opened && opened.element_id || "") === String(p.element_id || "")) ? openedLabel : "");
      if (elementId && elementLabel) selection.element_label = elementLabel.slice(0, 40);
      if (p.chunk_id) selection.chunk_id = String(p.chunk_id);
      // 焦点論文の参照（FD1 の「画面で選んだ論文」段）: discuss では開幕で選んだ論文、
      // それ以外は表示中トピックの教材が束ねる論文（1つのときだけ）。サーバはスコープとの
      // 積でしか使わない（FD2）。分からなければ載せない。
      const focusDocumentId = (state.currentTopicId === DISCUSS_TOPIC_ID)
        ? state.discussFocusDocumentId
        : state.topicMaterialDocumentId;
      if (focusDocumentId) selection.document_id = String(focusDocumentId);
      // 「動かして確かめる」で開いている自分の実行（SA層 4-e）。参照の id だけを渡し、事実文に
      // するのはサーバ（本人の run 以外は無視される）。開いていなければキーごと送らない。
      const simulationRunId = (window.SimulationLab && typeof window.SimulationLab.getSelectedRunId === "function")
        ? String(window.SimulationLab.getSelectedRunId() || "") : "";
      if (simulationRunId) selection.simulation_run_id = simulationRunId;
      // 手法のカード Phase 4（§8.2）: いま開いているカード、または「このカードについて尋ねる」の直後の
      // 1 往復だけ、カードのキー（参照）を載せる。本文・DTO は送らない（SA1）。
      if (window.MethodCard && typeof window.MethodCard.currentCardKey === "function") {
        const openCardKey = String(window.MethodCard.currentCardKey() || "");
        const askedCardKey = typeof window.MethodCard.takeAskCardKey === "function"
          ? String(window.MethodCard.takeAskCardKey() || "") : "";
        const methodCardKey = openCardKey || askedCardKey;
        if (methodCardKey) selection.method_card_key = methodCardKey.slice(0, 160);
      }
      // 第 25 周 第 10 波（IK-1113）: 「わたしの地図」で見ている場所の参照（パネルが開いているときだけ）。
      const pmRefs = (window.PersonalMapHome && typeof window.PersonalMapHome.getScreenContext === "function")
        ? window.PersonalMapHome.getScreenContext() : null;
      if (pmRefs && pmRefs.personal_map_node_id) {
        selection.personal_map_node_id = String(pmRefs.personal_map_node_id);
        if (pmRefs.personal_map_center_component_id) {
          selection.personal_map_center_component_id = String(pmRefs.personal_map_center_component_id);
        }
      }
      // 第 25 周 第 10 波（FD-note 4）: 分野の地図で場所を選んだ直後の 1 往復（地図はモーダルなので
      // 閉じてから尋ねる）と地図を開いている間だけ、開いた場所を「今の選択」として selection に載せる。
      // その往復を送ったら落とす（最後に開いた場所は view に残る）。トピックを移っても落とす。
      if ((state.atlasOverlayOpen || state.atlasNodeFreshForTurn) &&
          state.atlasLastNode && state.atlasLastNode.node_id) {
        selection.atlas_node_id = String(state.atlasLastNode.node_id).slice(0, 160);
      }
      state.atlasNodeFreshForTurn = false;
      const view = {
        mode: resolveScreenMode(),
        precision_reading: isPrecisionReadingOn(state.courseId),
      };
      // discuss のときだけスコープを申告する（画面文脈が範囲を広げてはならない = DM1。
      // 実際の範囲決定はサーバの明示状態が正で、これは表示の事実にすぎない）。
      if (p.discuss_scope) view.discuss_scope = String(p.discuss_scope);
      // IK-0907: この学習の中で「わたしの地図」を開いたか（真偽値のみ）。サーバは地図に何が出て
      // 何が出ないかの事実を添え、AI が地図に無い情報へ案内しないようにする。
      if (state.personalMapSeen) view.personal_map_seen = true;
      // IK-0907（第 4 周）: 分野の地図で最後に開いた場所の名前と状態の enum だけを申告する。
      // 札の意味の文はサーバの正本から引く（画面の文を送らない = SA1）。
      if (state.atlasLastNode && state.atlasLastNode.label) {
        view.atlas_node_label = String(state.atlasLastNode.label).slice(0, 40);
        if (state.atlasLastNode.status) view.atlas_node_status = String(state.atlasLastNode.status);
        if (state.atlasLastNode.ledger_status) view.atlas_node_ledger_status = String(state.atlasLastNode.ledger_status);
        // IK-1031: 参照（node_id）だけを渡す。パネルの文・論文の題名は送らない（SA1）。
        if (state.atlasLastNode.node_id) view.atlas_node_id = String(state.atlasLastNode.node_id).slice(0, 160);
      }
      return {
        screen: SCREEN_CONTEXT_SCREEN,
        selection: selection,
        view: view,
        visible_entities: screenContextEntities(),
      };
    } catch (_) {
      return null;
    }
  }

  // IK-0907（第 4 周）: 分野の地図で開いた場所を覚えておく（画面文脈の view にだけ使う）。
  document.addEventListener("atlas:nodeselect", function (e) {
    try {
      var nodeId = e && e.detail && e.detail.node_id;
      var data = window.AtlasOverlay && window.AtlasOverlay.data;
      var info = (nodeId && data && data.nodes && data.nodes[nodeId]) || null;
      if (!info || !info.label) return;
      state.atlasLastNode = {
        // IK-1031: 場所の参照（表示しない）。検証・承認の行と置かれた論文はサーバが解決する。
        node_id: String(nodeId),
        label: String(info.label),
        status: String(info.status || ""),
        ledger_status: String(info.ledger_status || ""),
      };
      // FD-note 4: 選んだ直後の 1 往復だけ「今の選択」。
      state.atlasNodeFreshForTurn = true;
    } catch (_) { /* fail-soft */ }
  });

  // FD-note 4: 分野の地図が開いているか（selection に場所を載せるのは開いている間だけ）。
  document.addEventListener("atlas:opened", function () { state.atlasOverlayOpen = true; });
  document.addEventListener("atlas:closed", function () { state.atlasOverlayOpen = false; });

  // 画面文脈アダプターの契約（window.<Screen>.getScreenContext）。
  window.LearningScreen = {
    getScreenContext: getScreenContext,
    // discuss 開幕の起点チップが属する論文（焦点論文の「画面で選んだ論文」段・参照のみ）。
    setDiscussFocusDocument: function (documentId) {
      state.discussFocusDocumentId = documentId ? String(documentId) : null;
    },
  };

  // ══════════════════════════════════════════════════════════════════
  // LLM 応答のストリーミング Phase 3-a
  // （docs/features/llm_response_streaming_design.md §2.2 / §5, ST8/ST9）
  //
  // 応答の到着を待たせない。ただし**ストリームは表示の先行であって正本ではない**
  // （ST1）ので、履歴・痕跡・出典チップ・数式・ドリルダウンはすべて `final` 後の
  // 従来経路（renderChat）でだけ作る。delta は本文の素のテキストを足すだけ。
  //
  //  - EventSource は使えない（Authorization ヘッダを付けられない。§2.1）。
  //    fetch + ReadableStream で text/event-stream を自前パースする。
  //  - ストリーム中は renderChat() を呼ばない（毎回 innerHTML 全再構築のため）。
  //  - 学習者に数値（トークン・秒・残回数）を出さない（ST8）。
  // ══════════════════════════════════════════════════════════════════

  // 停止・中断時の事実文（数値を含めない, ST8）。
  const STREAM_STOP_NOTICE = "途中で止めました。この応答は記録に残していません。";
  const STREAM_ERROR_NOTICE = "応答を受け取れませんでした。もう一度お試しください。";

  const _streamState = {
    active: false,      // ストリーム経路で送信中（停止ボタンを出す条件）
    controller: null,   // AbortController（停止ボタン）
    bubble: null,       // 逐次表示中の <div class="mg ai streaming">
    stanceEl: null,     // start で先出しした様相の1行（final 後に除去して二重描画を防ぐ）
    aborted: false,     // 本人が停止ボタンを押した
    clientFeaturesFetched: false,
  };

  // renderChat() は ca.innerHTML を全消去するため、停止・失敗の事実文は
  // renderChat() の**後**に1枚だけ足す（sendMessage の末尾で消費する）。
  let _pendingStreamNotice = null;

  // ログイン後に1回だけ取得する。失敗・非200 は false のまま（fail-to-current）。
  async function fetchClientFeaturesOnce() {
    if (_streamState.clientFeaturesFetched) return;
    _streamState.clientFeaturesFetched = true;
    try {
      const res = await apiFetch("/learning/client-features");
      if (!res.ok) return;
      const data = await res.json();
      state.clientFeatures = { chat_streaming: !!(data && data.chat_streaming) };
    } catch (_) { /* fail-to-current: 従来の JSON 経路のみ */ }
  }

  // ストリーム経路を使ってよい送信か。通常のテキスト送信だけが対象で、
  // 音声・casual（ハンズフリー）／書き直し（replace_message_id）／typed action は
  // 従来の JSON 経路を1バイトも変えずに通す（§5.1 / §5.4）。
  function shouldStreamChatTurn(payload, replaceMessageId) {
    if (!state.clientFeatures || state.clientFeatures.chat_streaming !== true) return false;
    if (replaceMessageId) return false;
    if (typeof voiceState !== "undefined" && voiceState.active) return false;
    if (!payload) return true;
    if (payload.intent_mode === "casual") return false;
    if (payload.support_action) return false;
    if (payload.ui_anchor) return false;
    return true;
  }

  // 自動スクロールは「すでに最下部付近にいるとき」だけ（読み返し中に引き戻さない, §5.3）。
  const STREAM_AUTOSCROLL_SLACK_PX = 40;
  function autoScrollChatIfAtBottom() {
    const ca = document.getElementById("chat-area");
    if (!ca) return;
    const atBottom = ca.scrollHeight - ca.scrollTop - ca.clientHeight <= STREAM_AUTOSCROLL_SLACK_PX;
    if (atBottom) ca.scrollTop = ca.scrollHeight;
  }

  // タイピングインジケータを逐次バブルに置き換える（renderChat は呼ばない）。
  function openStreamingBubble() {
    const ca = document.getElementById("chat-area");
    if (!ca) return null;
    const typing = ca.querySelector(".typing");
    if (typing && typing.parentNode) typing.parentNode.remove();
    const bubble = document.createElement("div");
    bubble.className = "mg ai streaming";
    ca.appendChild(bubble);
    _streamState.bubble = bubble;
    autoScrollChatIfAtBottom();
    return bubble;
  }

  // ストリームが使えず従来の JSON 経路へ退避するときに、消したタイピングインジケータを
  // 戻す（沈黙のまま待たせない）。renderChat は呼ばない（innerHTML 全再構築のため）。
  function restoreTypingIndicator() {
    const ca = document.getElementById("chat-area");
    if (!ca || !state.sending || ca.querySelector(".typing")) return;
    const wrap = document.createElement("div");
    wrap.className = "mg ai";
    const typing = document.createElement("div");
    typing.className = "typing";
    for (let i = 0; i < 3; i++) typing.appendChild(document.createElement("span"));
    wrap.appendChild(typing);
    ca.appendChild(wrap);
  }

  function closeStreamingBubble() {
    if (_streamState.stanceEl && _streamState.stanceEl.parentNode) _streamState.stanceEl.remove();
    if (_streamState.bubble && _streamState.bubble.parentNode) _streamState.bubble.remove();
    _streamState.stanceEl = null;
    _streamState.bubble = null;
  }

  // start の様相（{stance, source, label}）を本文到着前に1行だけ出す。規則は
  // renderStanceLine と同じ（推定・tutor 以外・discuss 中でない）。final 後の
  // renderChat が同じ行を描くので、ここで出した要素は closeStreamingBubble で消す。
  function showStreamingStanceLine(stance) {
    if (!stance || stance.source !== "inferred" || !stance.stance || stance.stance === "tutor") return;
    if (isDiscussMode()) return;
    const ca = document.getElementById("chat-area");
    if (!ca || !_streamState.bubble) return;
    const el = document.createElement("div");
    el.className = "stance-line";
    el.setAttribute("data-ui-anchor", "chat.stance-chip");
    const fact = document.createElement("span");
    fact.className = "stance-fact";
    fact.textContent = (stance.label || "") + "答えました。";
    el.appendChild(fact);
    ca.insertBefore(el, _streamState.bubble);
    _streamState.stanceEl = el;
  }

  // 送信ボタンを送信中だけ「停止」に差し替える（新しい帯・行を作らない, §5.3）。
  function setSendButtonStopMode(on) {
    const btn = document.getElementById("send-btn");
    if (!btn) return;
    if (on) {
      if (!btn.dataset.sendLabel) btn.dataset.sendLabel = btn.textContent;
      btn.textContent = "停止";
      btn.classList.add("stop-mode");
      btn.title = "生成を止める（この応答は記録に残りません）";
    } else {
      btn.textContent = btn.dataset.sendLabel || "送信";
      btn.classList.remove("stop-mode");
      btn.title = "送信（回答が教材由来か自動で判定し、出典タブと回答欄に表示します）";
    }
  }

  function abortChatStream() {
    if (!_streamState.active || !_streamState.controller) return;
    _streamState.aborted = true;
    try { _streamState.controller.abort(); } catch (_) { /* noop */ }
  }

  // `event: name` + `data: <JSON 1行>` の1フレームを分解する。
  function parseSseFrame(frame) {
    let name = "message";
    const dataLines = [];
    frame.split("\n").forEach(function (line) {
      if (line.indexOf("event:") === 0) name = line.slice(6).trim();
      else if (line.indexOf("data:") === 0) dataLines.push(line.slice(5).replace(/^ /, ""));
    });
    if (!dataLines.length) return null;
    try {
      return { name: name, data: JSON.parse(dataLines.join("\n")) };
    } catch (_) {
      return null;
    }
  }

  // SSE を読み切る。戻り値の status:
  //   "final"       … final イベントを受け取った（data に LearningChatResponse 相当）
  //   "aborted"     … 本人の停止（reason:"user"）／start 後の切断（reason:"error"）
  //   "unsupported" … 404 or start 前のネットワーク失敗 → JSON 経路で1回だけ再送する
  //   "http_error"  … 権限・quota 等（従来の JSON 経路と同じくエラー表示にする）
  // この関数（と下請け）は renderChat() を呼ばない（delta ごとの全再構築禁止, §5.1）。
  async function runChatStream(path, bodyText) {
    const controller = new AbortController();
    _streamState.controller = controller;
    _streamState.aborted = false;
    const headers = { "Content-Type": "application/json" };
    if (state.token) headers["Authorization"] = "Bearer " + state.token;

    let res;
    try {
      res = await fetch(API + path, {
        method: "POST", headers: headers, body: bodyText, signal: controller.signal,
      });
    } catch (_) {
      return { status: "unsupported" };  // start 前の失敗 → JSON 経路へ退避
    }
    // 404 = フラグ off。401 = トークン失効: 従来経路（apiFetch）に流して既存の
    // ログアウト処理（トークン破棄・各モジュールの invalidate）へ合流させる。
    if (res.status === 404 || res.status === 401) return { status: "unsupported" };
    if (!res.ok || !res.body || typeof res.body.getReader !== "function") {
      return { status: "http_error", httpStatus: res.status };
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    let started = false;
    let finalData = null;
    let errorSeen = false;

    for (;;) {
      let chunk;
      try {
        chunk = await reader.read();
      } catch (_) {
        break;  // abort / 切断
      }
      if (chunk.done) break;
      // 改行の正規化はバッファ全体に掛ける（CRLF が chunk 境界で割れても壊れない）。
      buf = (buf + decoder.decode(chunk.value, { stream: true })).replace(/\r\n/g, "\n");
      let idx;
      while ((idx = buf.indexOf("\n\n")) !== -1) {
        const ev = parseSseFrame(buf.slice(0, idx));
        buf = buf.slice(idx + 2);
        if (!ev) continue;
        if (ev.name === "start") {
          started = true;
          if (!_streamState.bubble) openStreamingBubble();
          showStreamingStanceLine(ev.data && ev.data.stance);
        } else if (ev.name === "delta") {
          if (!_streamState.bubble) openStreamingBubble();
          if (_streamState.bubble && ev.data && typeof ev.data.t === "string") {
            // HTML は挿入しない（textContent のみ）。整形は final 後の renderChat。
            _streamState.bubble.textContent += ev.data.t;
            autoScrollChatIfAtBottom();
          }
        } else if (ev.name === "final") {
          finalData = ev.data;
        } else if (ev.name === "error") {
          errorSeen = true;
        }
      }
      if (finalData) break;
    }
    try { reader.cancel(); } catch (_) { /* 既に閉じている */ }

    // final が届いていればサーバ側の往復は完了・保存済みなので、停止ボタンと
    // 競合したときも final を採る（保存された往復をクライアントだけ捨てない）。
    if (finalData) return { status: "final", data: finalData };
    if (_streamState.aborted) return { status: "aborted", reason: "user" };
    if (errorSeen || started) return { status: "aborted", reason: "error" };
    return { status: "unsupported" };  // 1バイトも受け取れていない → JSON 経路へ
  }

  // 中断・失敗した往復は記録しない（O-1 裁定 / ST1）。発話は入力欄へ戻し、
  // クライアント履歴からも取り除く（片肺の往復を次の history に混ぜない, §5.1）。
  function rollbackStreamedTurn(userMsgId, text, notice) {
    const idx = _findMessageIndexById(userMsgId);
    if (idx !== -1) state.chatMessages = state.chatMessages.slice(0, idx);
    const input = document.getElementById("chat-input");
    if (input && !input.value) {
      input.value = text || "";
      input.focus();
    }
    _pendingStreamNotice = notice;
  }

  // renderChat() の後に1枚だけ足す控えめな事実文（警告色にしない・数値を出さない）。
  function showStreamNotice(message) {
    const ca = document.getElementById("chat-area");
    if (!ca || !message) return;
    const el = document.createElement("div");
    el.className = "stream-notice";
    el.textContent = message;
    ca.appendChild(el);
    ca.scrollTop = ca.scrollHeight;
  }

  async function sendMessage(text, actionPayload) {
    if (!text || state.sending || !state.currentTopicId) return null;
    // レクチャー外科手術 案①（§15）: 講義再生中に composer（sendMessage は全送信経路の
    // 合流点）から送信したら講義音声を自動一時停止する。旧 openInterruptChat の一時停止
    // ロジックを流用し、第2 composer（lecture-chat-popup）は廃止して通常送信へ一本化する。
    if (typeof lectureState !== "undefined" && lectureState.active && lectureState.playing) {
      pauseLectureForQuestion();
    }
    collapseMaterialForChat();  // 機能2: 送信時に教材区画を自動で畳む
    let respData = null;  // 音声会話モードが answer/sources を使うため応答を返す

    // 機能3（書き直し）: _replace_message_id が指定されていれば、その往復以降を
    // クライアント履歴から取り除いてから新しいターンを積む。サーバへは replace_message_id を
    // 送り、サーバ正本の履歴も同位置で切り詰め・派生痕跡を supersede させる。
    let replaceMessageId = null;
    if (actionPayload && actionPayload._replace_message_id) {
      replaceMessageId = actionPayload._replace_message_id;
      delete actionPayload._replace_message_id;
      const ri = _findMessageIndexById(replaceMessageId);
      if (ri !== -1) state.chatMessages = state.chatMessages.slice(0, ri);
    }

    // クライアントで採番し、サーバ永続履歴・関心痕跡と同じ id を in-memory にも持たせる
    // （「この問いに戻る」でこの往復へジャンプするためのアンカー）。
    const userMsgId = genMsgId();
    state.chatMessages.push({ role: "user", content: text, id: userMsgId });
    state.sending = true;
    renderChat();

    // Clear input
    const input = document.getElementById("chat-input");
    if (input) input.value = "";

    // detour 中の自由質問でも origin（復帰先）が失われないよう、明示 payload が
    // support_context を持たない場合は現在のセッション文脈を補完する。
    const payload = Object.assign({}, Session.contextPayload(), actionPayload || {});
    // 確認問題の壁打ちは開幕1通で終わらない。追撃の「答えを教えて」でも直答に戻らない
    // よう、壁打ち継続中は明示指定が無ければ check_scaffold を補う。
    if (state.checkScaffoldActive && payload.check_scaffold === undefined) {
      payload.check_scaffold = true;
    }
    // discuss モード（論文と話す）Phase 2: 開幕画面のチップ／分岐チップは sendWith を
    // 経由しないため、ここで最終フォールバックとして intent_mode を補う
    // （sendWith 等が明示指定済みなら上書きしない）。
    if (isDiscussMode() && !payload.intent_mode) {
      payload.intent_mode = "discuss";
      payload.discuss_scope = payload.discuss_scope || state.discussScope || "course_sources";
    }
    // L2: いまの読み位置（segment/scroll）。寄り道に入る瞬間の origin に正確に焼き込む。
    const anchorAtAsk = Session.currentAnchor();
    // 構造帰属（方法A）: 「ここについて質問」で選択したテキストをこの1問にだけ添える。
    if (state.pendingSelection && !payload.selection_text) {
      payload.selection_text = state.pendingSelection.text;
      // 区画が決まらなかった選択は番号を送らない（0 を既定にしない = 学ぶ単位 P2-7）。
      // サーバが教材本文との逐語一致で解決し、決まらなければ場所は空のまま記録する。
      if (state.pendingSelection.segment_id !== null &&
          state.pendingSelection.segment_id !== undefined) {
        payload.selection_segment_id = state.pendingSelection.segment_id;
      }
    }
    clearPendingSelection();

    // 教材ホバー + ラッチ（学習UI再編 Phase 3, §6.2/§7/IH3/IH5）: 可視のピン留め
    // ツールチップが実在する場合のみ、既存の方法A（element_id/element_type/
    // element_label/chunk_id）でアンカーを添付する。判定は「_latchState.pinned かつ
    // DOM 上のツールチップが実際に表示中（tip && !tip.hidden）」を唯一の真実源にする
    // — 不可視になったラッチ値を送らない（IH3）。明示アンカー経由（EXPLAIN_GRAPH_ELEMENT
    // 等）が既に element_id を積んでいれば上書きしない。sendMessage は全送信経路
    // （composer/音声/discuss/書き直し等）の合流点のため、ここ一箇所で足りる。
    const _materialTip = document.getElementById("inspect-tooltip");
    const _pinVisible = _latchState.pinned && !!_materialTip && !_materialTip.hidden;
    // 画面文脈アダプター Phase 4: ラッチ元の生 kind は clearMaterialLatch より前に控える
    // （送信ボディには載せず、screen_context.selection.element_type の解決にだけ使う）。
    let _latchKind = "";
    if (_pinVisible && _latchState.anchor) {
      _latchKind = _latchState.anchor.kind || "";
      if (!payload.element_id) {
        payload.element_id = _latchState.anchor.element_id;
        payload.element_type = _latchState.anchor.element_type;
        payload.element_label = _latchState.anchor.element_label;
        if (_latchState.anchor.chunk_id) payload.chunk_id = _latchState.anchor.chunk_id;
      }
      clearMaterialLatch(); // 使う/使わないに関わらず、送信の瞬間にラッチは消費される。
    }

    const chatPath = "/learning/courses/" + state.courseId + "/topics/" + state.currentTopicId + "/chat";
    const requestBody = JSON.stringify({
      message: text,
      message_id: userMsgId,
      history: state.chatMessages.slice(0, -1),
      position_anchor: anchorAtAsk,
      ...(replaceMessageId ? { replace_message_id: replaceMessageId } : {}),
      ...payload,
      // §4-3: ヘルプボタン・通常送信・音声経路すべてがこの1関数を通る
      // （sendMessage が全送信経路の合流点のため、payload 側の値より必ず優先する）。
      screen_mode: resolveScreenMode(),
      // 画面文脈アダプター Phase 4（SA1）: 参照だけを足す。テキスト送信・🤖 音声
      // ループ・チップからの質問・discuss すべてがこの1関数を通るため、ここ一箇所で
      // 全経路に載る。組めなければ null（サーバは無視する）。
      screen_context: getScreenContext(payload, _latchKind),
    });

    // LLM 応答のストリーミング Phase 3-a: 通常のテキスト送信だけ /chat/stream を試す。
    // フラグ off・404・start 前の失敗はこの1回だけ従来の JSON 経路で再送する
    // （fail-to-current）。中断・失敗した往復は記録しない（ST1 / O-1 裁定）。
    let needJsonRequest = true;
    let streamAborted = false;
    try {
      // ストリーム経路と JSON 経路は「完成した応答（data）を1つ得る」ところまでが違うだけで、
      // 以降の適用は下の `if (data)` ブロック1本を共有する（ST7: final は非ストリーム版と同値）。
      let data = null;
      if (shouldStreamChatTurn(payload, replaceMessageId)) {
        const streamed = await runStreamingChatTurn(chatPath + "/stream", requestBody, userMsgId, text);
        needJsonRequest = streamed.retryWithJson;
        streamAborted = streamed.aborted;
        data = streamed.data;
      }
      if (needJsonRequest && !streamAborted) {
        const res = await apiFetch("/learning/courses/" + state.courseId + "/topics/" + state.currentTopicId + "/chat", {
          method: "POST",
          body: requestBody,
        });
        if (res.ok) {
          data = await res.json();
        } else {
          state.chatMessages.push({ role: "assistant", content: "エラーが発生しました。もう一度お試しください。" });
        }
      }
      if (data) {
        respData = data;
        // discuss モード（論文と話す）Phase 2: 着地画面の無活動タイムアウト（トリガー③）用。
        if (isDiscussMode() && window.Discuss) window.Discuss.notifyActivity();
        setLearningSupportFromResponse(data);
        // L2 寄り道先ラベル: 寄り道に入ったら、その入口となった問い本文を origin に添える
        // （status_label のような汎用語ではなく、何に寄り道したかを実体で示す）。
        if (Session.inDetour() && state.learningSupport) {
          state.learningSupport.detour_label = text;
          saveLearningSupportContext();
        }
        // L1/L2: tier・根拠・位置アンカーを保持（Stage M は mock を含む）。
        state.lastSources = data.sources || [];
        state.lastOverallTier = data.overall_tier || null;
        state.lastGrounding = data.content_grounding || null;
        // 構造帰属（方法A）: 同期記録された明示アンカーを発話バブルのチップに反映する。
        if (data.structure_anchor) {
          for (let i = state.chatMessages.length - 1; i >= 0; i--) {
            if (state.chatMessages[i].id === userMsgId) {
              state.chatMessages[i].structure_anchor = data.structure_anchor;
              break;
            }
          }
        }
        state.chatMessages.push({
          role: "assistant",
          content: data.answer,
          next_actions: data.next_actions || [],
          support_mode: data.support_mode || "",
          status_label: data.status_label || "",
          origin: data.origin || null,
          // ── B層 Stage M ──
          overall_tier: data.overall_tier || null,
          content_grounding: data.content_grounding || null,
          sources: data.sources || [],
          // ヘルプルート（§1-3-6）: マニュアル出典。sources/tier とは別軸で、
          // HELP 応答時のみ非 null。chunk ではないので /source-chunk/ には繋がない。
          manual_citations: data.manual_citations || null,
          position_anchor: data.position_anchor || null,
          // 分野の地図 (Issue C-3): 学習パス提案カード
          atlas_path_card: registerAtlasPathCard(data.atlas_path_card),
          // 構造帰属（方法C）: 回答末尾の1タップ確認プロンプト（ゲート済みのときのみ）
          anchor_confirm: data.anchor_confirm || null,
          // 鏡面化（EX-3b）: 言い直し部分（サーバ抽出済み）。メモリ内の表示にのみ使い、
          // localStorage へは保存しない・鏡文そのものを再送信しない。
          mirror: data.mirror || null,
          // 入口統合 Phase 1（§5/§6）: この往復をどの様相で答えたかの事実
          // （{stance, source, label}。数値は含まない）。推定のときだけ 1 行描く。
          stance: data.stance || null,
          // 応答の骨格（RS1〜RS5）: {closing_question, has_gate, mirror_kept}（数値なし）。
          // 末尾の問い返しを独立段落で描くのに使う。
          shape: data.shape || null,
          // IK-0545: 逐語引用と出典本文の一致検査の事実（{checked, unmatched:[{citation, quotes, note}]}。
          // 数値なし）。一致を確認できなかった出典にだけ事実文の 1 行を添える。
          citation_check: data.citation_check || null,
          // 訂正（聞き直し）で「同じ位置から」再処理するための元 user メッセージ id。
          reply_to_id: userMsgId,
          mock: isMock(data),
        });
        // Issue #145: 個人レイヤーの更新を反映する
        if (data.course_update) {
          if (data.course_update.personal_layer) {
            // レイヤー型更新: personal_layer をマージする
            if (!state.personalLayer) {
              state.personalLayer = { misconceptions_by_topic: {}, chat_anchors: {} };
            }
            const newPersonal = data.course_update.personal_layer;
            if (newPersonal.misconceptions_by_topic) {
              Object.assign(
                state.personalLayer.misconceptions_by_topic,
                newPersonal.misconceptions_by_topic
              );
            }
          } else {
            // 旧形式フォールバック（topics/concepts の直接更新）
            Object.assign(state.course, data.course_update);
          }
          renderSidebar();
          renderRightPanel();
        }
      }
    } catch (err) {
      state.chatMessages.push({ role: "assistant", content: "サーバーに接続できません。" });
    }

    state.sending = false;
    // 機能1: この往復の user メッセージ（新しい問い）の先頭へ着地させる。成功・エラー
    // どちらの経路でもここに合流するので1箇所で済む。
    _pendingScrollMsgId = userMsgId;
    renderChat();
    // 停止・失敗の事実文は renderChat（innerHTML 全再構築）の後に1枚だけ足す。
    if (_pendingStreamNotice) {
      showStreamNotice(_pendingStreamNotice);
      _pendingStreamNotice = null;
    }
    renderRightPanel();  // L1: 直近回答の tier を Sources タブへ反映
    return respData;
  }

  // ストリーム1往復の UI 制御（停止ボタン・逐次バブル・後始末）。本文の適用は
  // 従来の JSON 経路とまったく同じ applyChatTurnResponse を通す（ST7）。
  async function runStreamingChatTurn(streamPath, requestBody, userMsgId, text) {
    _streamState.active = true;
    setSendButtonStopMode(true);
    openStreamingBubble();
    let result;
    try {
      result = await runChatStream(streamPath, requestBody);
    } finally {
      _streamState.active = false;
      _streamState.controller = null;
      setSendButtonStopMode(false);
      closeStreamingBubble();
    }
    if (result.status === "final") {
      // 応答の適用（履歴・出典・チップ・数式）は sendMessage 側の共通ブロックが行う。
      return { retryWithJson: false, aborted: false, data: result.data };
    }
    if (result.status === "aborted") {
      rollbackStreamedTurn(
        userMsgId, text,
        result.reason === "user" ? STREAM_STOP_NOTICE : STREAM_ERROR_NOTICE
      );
      return { retryWithJson: false, aborted: true, data: null };
    }
    if (result.status === "http_error") {
      state.chatMessages.push({ role: "assistant", content: "エラーが発生しました。もう一度お試しください。" });
      return { retryWithJson: false, aborted: false, data: null };
    }
    // unsupported: 以降のセッションでは試さず、この1回だけ従来経路で送り直す。
    state.clientFeatures = { chat_streaming: false };
    restoreTypingIndicator();
    return { retryWithJson: true, aborted: false, data: null };
  }


  // ── Tab Switching ──────────────────────────────────────────────────
  function initTabs() {
    document.getElementById("tabBar").addEventListener("click", function (e) {
      var btn = e.target.closest("button");
      if (!btn || !btn.dataset.tab) return;
      this.querySelectorAll("button").forEach(function (b) { b.classList.remove("on"); });
      btn.classList.add("on");
      document.querySelectorAll(".tp").forEach(function (p) { p.classList.remove("vis"); });
      var target = document.getElementById("tab-" + btn.dataset.tab);
      if (target) target.classList.add("vis");
    });
  }

  // ══════════════════════════════════════════════════════════════════
  // インスペクト・モード（学習UI再編 Phase 2, docs/features/
  // learning_ui_inspect_hover_design.md §4/§5/§8）。
  //
  // トップバー「？」を画面全体の「使い方インスペクト」トグルとして扱う。ON 中は
  // UI 論理アンカー（data-ui-anchor 属性を持つ要素、IH9）へのホバーでマニュアル節
  // ツールチップを表示する（既に配信済みの静的データのみ・LLM/チャットAPI 0回、IH2）。
  // クリックは解除のみ（IH4）。ON のまま composer/音声で発話すると、無条件で
  // usage_help ルートへ確定する（§4.1・sendWith/handleVoiceSegment 側で分岐）。
  // ══════════════════════════════════════════════════════════════════
  const _inspectState = {
    active: false,
    anchors: null,          // GET /learning/help/ui-anchors のキャッシュ（フェッチ前は null）
    anchorsFetched: false,  // 1回だけフェッチする（失敗時も再フェッチしない。fail-closed）
    hoveredAnchorId: null,  // 最後にホバー/ツールチップ表示したアンカーID（発話送信時の ui_anchor）
    reportedNoHitIds: new Set(), // IH10: セッション内 no_hit dedup（anchor 単位で1回まで）
    noHitTimer: null,
  };

  // ログイン時に1回だけフェッチしてメモリキャッシュする（ホバーごとの API コールはしない）。
  // 失敗時は空オブジェクト（fail-closed でツールチップは常に「未整備」扱いになる。
  // リトライは連打しない — inspect を何度 ON/OFF してもフェッチは初回の1回のみ）。
  async function fetchUiAnchorsOnce() {
    if (_inspectState.anchorsFetched) return;
    _inspectState.anchorsFetched = true;
    try {
      const res = await apiFetch("/learning/help/ui-anchors");
      const data = res.ok ? await res.json() : null;
      _inspectState.anchors = (data && data.anchors) || {};
    } catch (_) {
      _inspectState.anchors = {};
    }
  }

  function hideInspectTooltip() {
    if (_inspectState.noHitTimer) { clearTimeout(_inspectState.noHitTimer); _inspectState.noHitTimer = null; }
    const tip = document.getElementById("inspect-tooltip");
    if (tip) { tip.hidden = true; tip.innerHTML = ""; }
  }

  const INSPECT_TOOLTIP_GAP = 8;      // アンカーとツールチップの隙間
  const INSPECT_TOOLTIP_MARGIN = 12;  // 画面端・固定要素との余白
  // 本文が安全域に収まらないときに順に試す幅（狭い順）。長い節でも全文が読めるように
  // 幅を広げて高さを削るために使う（_positionInspectTooltip 参照）。
  const INSPECT_TOOLTIP_WIDTHS = [320, 460, 560];

  // マニュアル本文は Markdown で書かれているが、ツールチップは素のテキスト
  // （white-space: pre-wrap）として出すため、強調記号がそのまま見えてしまう。
  // 表示用に記号だけを落とす（本文の語は変えない・要約もしない）。
  function _plainManualText(text) {
    return String(text || "")
      .replace(/\*\*([\s\S]+?)\*\*/g, "$1")
      .replace(/__([\s\S]+?)__/g, "$1")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  }

  // ツールチップより手前に居座る固定要素（トップバー・インスペクトバナー）の下端を返す。
  // 上方向に出したツールチップがこれを越えると本文の冒頭が隠れて読めなくなるため、
  // 表示領域の上限として使う（下端は画面下）。
  function _inspectSafeTopBound() {
    let bound = 0;
    const fixedEls = [document.querySelector(".topbar"), document.getElementById("inspect-banner")];
    for (const el of fixedEls) {
      if (!el || el.hidden) continue;
      const rect = el.getBoundingClientRect();
      if (rect.height > 0) bound = Math.max(bound, rect.bottom);
    }
    return bound;
  }

  function _positionInspectTooltip(tip, anchorEl) {
    const r = anchorEl.getBoundingClientRect();

    // 固定要素に隠れない範囲を安全域とし、どこに出す場合もこの中へ収める。
    const safeTop = _inspectSafeTopBound() + INSPECT_TOOLTIP_MARGIN;
    const safeBottom = window.innerHeight - INSPECT_TOOLTIP_MARGIN;
    const safeHeight = Math.max(80, safeBottom - safeTop);
    const spaceBelow = safeBottom - (r.bottom + INSPECT_TOOLTIP_GAP);
    const spaceAbove = (r.top - INSPECT_TOOLTIP_GAP) - safeTop;

    // 全文が安全域に収まる最も狭い幅を探す。ツールチップは pointer-events:none で
    // 内部スクロールができないため、狭いまま縦に伸ばすと本文が途中で切れて続きを
    // 読む手段がなくなる（節が長いマニュアルで実際に切れていた）。まず幅を広げて
    // 高さを削り、それでも収まらないときだけクランプする。
    let tw = 0;
    let th = 0;
    for (let i = 0; i < INSPECT_TOOLTIP_WIDTHS.length; i++) {
      tw = Math.min(INSPECT_TOOLTIP_WIDTHS[i], window.innerWidth - 24);
      tip.style.width = tw + "px";
      tip.style.maxWidth = tw + "px"; // CSS の max-width を上書きして実際に広げる
      tip.style.maxHeight = "none";   // 実測前にクランプを解除（残っていると測り違える）
      th = tip.offsetHeight;
      if (th <= safeHeight) break;
    }
    tip.style.left = Math.max(12, Math.min(r.left, window.innerWidth - tw - 12)) + "px";

    // 下に入りきるなら下、上に入りきるなら上。どちらにも入らない場合は安全域いっぱいに
    // 出す（アンカーに重なってもよい。上下の狭い側に押し込めて切るより全文が読める）。
    if (th <= spaceBelow) {
      tip.style.bottom = "auto";
      tip.style.top = Math.max(safeTop, r.bottom + INSPECT_TOOLTIP_GAP) + "px";
      tip.style.maxHeight = Math.max(80, spaceBelow) + "px";
    } else if (th <= spaceAbove) {
      tip.style.top = "auto";
      tip.style.bottom = (window.innerHeight - r.top + INSPECT_TOOLTIP_GAP) + "px";
      tip.style.maxHeight = Math.max(80, spaceAbove) + "px";
    } else {
      tip.style.bottom = "auto";
      tip.style.top = safeTop + "px";
      tip.style.maxHeight = Math.max(80, safeHeight) + "px";
    }
  }

  // IH10: 一定時間（既定 1 秒）ツールチップが表示され続けた場合のみ、未整備アンカーの
  // no_hit をセッション内 anchor 単位で1回まで記録する（ホバーの生イベント自体は記録しない）。
  const INSPECT_NO_HIT_DWELL_MS = 1000;

  // UI 論理アンカーへのホバー中に出すツールチップ（IH1 出所チップ付き・IH7 数値非表示）。
  // 既に配信済みのマニュアル節データを見せるだけで、LLM・チャットAPI は一切呼ばない（IH2）。
  function showInspectTooltip(anchorEl, anchorId) {
    hideInspectTooltip();
    _inspectState.hoveredAnchorId = anchorId;
    const tip = document.getElementById("inspect-tooltip");
    if (!tip) return;
    const entry = (_inspectState.anchors || {})[anchorId] || null;
    if (entry) {
      tip.innerHTML =
        '<div class="inspect-tooltip-source">📖 使い方</div>' +
        '<div class="inspect-tooltip-title">' + escHtml(_plainManualText(entry.title)) + "</div>" +
        '<div class="inspect-tooltip-body">' + escHtml(_plainManualText(entry.body)) + "</div>";
    } else {
      // IH8: 未整備は固定事実文のみ。生成で埋めない。
      tip.innerHTML =
        '<div class="inspect-tooltip-source">📖 使い方</div>' +
        '<div class="inspect-tooltip-body">この部分の説明はまだ用意されていません</div>';
      _inspectState.noHitTimer = setTimeout(function () {
        reportInspectNoHit(anchorId);
      }, INSPECT_NO_HIT_DWELL_MS);
    }
    tip.hidden = false;
    _positionInspectTooltip(tip, anchorEl);
  }

  function reportInspectNoHit(anchorId) {
    if (_inspectState.reportedNoHitIds.has(anchorId)) return;
    _inspectState.reportedNoHitIds.add(anchorId);
    apiFetch("/learning/help/ui-anchor-events", {
      method: "POST",
      body: JSON.stringify({ anchor_id: anchorId, kind: "no_hit" }),
    }).catch(function () { /* fail-open: 記録できなくても UX は止めない（no_hit はベストエフォート） */ });
  }

  function setInspectMode(active) {
    if (_inspectState.active === active) return;
    _inspectState.active = active;
    document.body.classList.toggle("inspect-mode", active);
    const banner = document.getElementById("inspect-banner");
    if (banner) banner.hidden = !active;
    hideInspectTooltip();
    _inspectState.hoveredAnchorId = null;
    // §4.1: インスペクト ON 中は教材ホバー/ラッチを使わない（排他）。ON へ入る瞬間、
    // 残っている教材ラッチ（ピン留め）を強制解除し、共有しているツールチップ容器を
    // インスペクト側が引き継げるようにする（Phase 3, learning_ui_inspect_hover_design.md §6）。
    if (active) clearMaterialLatch();
    if (active) fetchUiAnchorsOnce(); // 万一ログイン時フェッチが未了なら保険で試す（二重フェッチ防止済み）
  }

  function toggleInspectMode() {
    setInspectMode(!_inspectState.active);
  }

  // インスペクト中の発話（composer のテキスト送信・音声どちらからも呼ばれる）を
  // typed usage_help として送る。旧「❓使い方」ボタンの送信ロジック（入力欄が空なら
  // 固定文にフォールバック）をそのまま再利用する（§4.1・§8）。
  function sendUsageHelpMessage(typedText) {
    var typed = (typedText || "").trim();
    var text = typed || "この画面の使い方を教えてください";
    sendMessage(text, { support_action: "usage_help", ui_anchor: _inspectState.hoveredAnchorId || null });
  }

  function initInspectMode() {
    // IH4: インスペクト中のクリックは解除のみ。capture フェーズで document 全体を
    // 先取りし、下の操作（送信・削除等）へ絶対に伝播させない（stopPropagation により
    // target/bubble フェーズへ到達しない）。「？」ボタン自身とバナー内だけは
    // 通常のクリック動作を許可する（トグル自体はボタンの bubble リスナーが行う）。
    document.addEventListener("click", function (e) {
      if (!_inspectState.active) return;
      if (e.target.closest("#help-usage-btn, #inspect-banner")) return;
      e.preventDefault();
      e.stopPropagation();
      setInspectMode(false); // release のみ。下の操作は実行しない。
    }, true);

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && _inspectState.active) setInspectMode(false);
    });

    // ホバー対象は data-ui-anchor 登録済み要素のみ（IH9。素の本文段落は対象外 —
    // 段落は既存のテキスト選択→「ここについて質問」経路を使う）。
    document.addEventListener("mouseover", function (e) {
      if (!_inspectState.active) return;
      const el = e.target.closest("[data-ui-anchor]");
      if (!el) return;
      showInspectTooltip(el, el.getAttribute("data-ui-anchor"));
    });
    document.addEventListener("mouseout", function (e) {
      if (!_inspectState.active) return;
      const el = e.target.closest("[data-ui-anchor]");
      if (!el) return;
      if (e.relatedTarget && el.contains(e.relatedTarget)) return;
      hideInspectTooltip();
    });
  }

  // ══════════════════════════════════════════════════════════════════
  // 教材ホバー + ラッチ（学習UI再編 Phase 3, docs/features/
  // learning_ui_inspect_hover_design.md §5.1/§6/§7/§8）。
  //
  // インスペクト・モード（Phase 2）が使うツールチップ基盤（#inspect-tooltip 容器・
  // _positionInspectTooltip の位置決め関数）をそのまま再利用する（第2のツールチップ
  // 実装をコピペしない）。両モードは排他: インスペクト ON 中は教材ツールチップを
  // 出さない（§4.1 マトリクス）。インスペクトへ入る瞬間、既存の教材ラッチは
  // setInspectMode(true) 側から強制解除する。
  //
  // ホバー対象は data-evidence-ref（"kind:id"）を持つ要素のみ（IH9）:
  // componentチップ（⚓ .ls-material-evidence-chip）・数式ブロック（.ls-material-embed）・
  // 図カード（.material-figure / .ls-material-evidence-card）・出典カード
  // （.ls-material-evidence-card）。renderMaterialChunk が教材区画・レクチャースライド・
  // ボイスパネル・出典ポップアップのどこで描画してもこの属性は共通で付くため、
  // コンテナ側で分岐する必要が無い。素の本文段落には data-evidence-ref が付かないため
  // 自然に対象外になる（IH9）。
  //
  // 内容は renderMaterialChunk がその場で既に持っているデータ（evidence_items /
  // formulas / figures）だけを見せる（IH2: API・LLM を一切呼ばない）。
  // ══════════════════════════════════════════════════════════════════
  const _latchState = {
    pinned: false,   // ピン留め済みか（true のときのみ送信時にアンカーを添付できる, IH3/IH5）
    anchor: null,    // ピン留め対象 { element_id, element_type, element_label, chunk_id }
    hoverRef: null,  // 現在ホバー中（ピン留め前の候補）の data-evidence-ref
    hoverEl: null,   // 現在ホバー中の DOM 要素（ラッチ時の対象特定・chunk_id 逆引きに使う）
  };

  // kind（"component"/"claim"/"equation"/"figure"/"source" 等）→ 既存の structure_anchor
  // 方法A の element_type 語彙（anchor_type_for_element の入力語彙）への変換。
  // equation は「数式」アンカー種別に正しくマップされる "formula" を使う。他の kind は
  // 対応する専用語彙が無いため、backend 側の既定フォールバック（"concept"）に委ねる
  // （backend/core は変更しない）。
  function materialAnchorElementType(kind) {
    return kind === "equation" ? "formula" : "concept";
  }

  // data-evidence-ref に登録済みのアイテム（evidence_items の kind=component/claim/
  // equation/figure/source、または chunk.figures の figure オブジェクト）から、
  // ツールチップに出す {label, body} を作る。フィールド名の形が異なる2系統
  // （title/summary 系と caption/explanation 系）を緩く正規化するだけで、
  // 新しい取得は一切行わない（IH2）。
  //
  // **要素そのものを再掲しない**（EH1, docs/features/equation_hover_content_design.md）:
  // 数式は本文カードが KaTeX で整形表示しているので、latex / raw_text をここに出すと
  // 「未レンダリングの同じ式」という劣化コピーにしかならない。ホバーが答えるのは
  // 「この式は何で、なぜここにあるか」だけ — 役割 / 意味の要約 / 記号の意味 / 読み下し。
  // 表示できる材料が何も無ければ null を返し、呼び出し側が IH8 の固定文へ落とす。
  // 数式を*読むための*材料を行に組み立てる共通関数。ホバー（evidence_item 由来）と
  // 「文脈を見る」パネル（element_context の focus 由来）が**同じことを言う**ための
  // 単一実装（EC5, docs/features/equation_context_panel_display_design.md §3）。
  // 入力は {role_in_argument, semantic_kind|summary|explanation, symbols, plain_text}。
  function equationExplanatoryLines(src, skipText) {
    var lines = [];
    if (!src) return lines;
    // 役割（A層 role_in_argument の統制語彙 → 表示名は ElementVocab が正本）。
    var vocab = window.ElementVocab;
    var roleLabel = vocab && vocab.equationRoleLabel ? vocab.equationRoleLabel(src.role_in_argument) : "";
    if (roleLabel) lines.push("この節での役割: " + roleLabel);
    // 意味の要約。evidence_item は summary / semantic_kind、element_context の focus は
    // semantic_kind（無ければ W層の読み下し intrinsic_summary）を持つ。
    var text = src.explanation || src.summary || src.semantic_kind || src.intrinsic_summary
      || src.caption || "";
    if (text && text !== skipText) lines.push(text);
    // 復元由来の式の事実文（サーバが latex_note に載せる。文言は label_vocab が正本で
    // JS にミラーしない。数値は来ない）。
    var reconstructedNote = src["latex_note"];
    if (reconstructedNote) lines.push(reconstructedNote);
    // 記号の意味（意味が解決できている記号だけ。最大4件）。
    var symbols = [];
    var rawSymbols = src.symbols || [];
    for (var i = 0; i < rawSymbols.length && symbols.length < 4; i++) {
      var sym = rawSymbols[i];
      if (sym && sym.symbol && sym.meaning) symbols.push(sym.symbol + ": " + sym.meaning);
    }
    if (symbols.length) lines.push("記号 — " + symbols.join(" / "));
    // 読み下し（音声用に生成済みの plain_text。式が読めない学習者への補助）。
    if (src.plain_text && src.plain_text !== text) lines.push("読み: " + src.plain_text);
    // 成立条件（A層 assumptions の先頭1件。原文のまま出す — 訳さない。§6 S1。
    // element_context の focus は intrinsic.conditions 側に持つため両キーを受ける）。
    var conds = src.assumptions || src.conditions || [];
    if (conds.length && conds[0]) lines.push("成立条件: " + conds[0]);
    // 掲載節（snapshot に載っているときだけ。EH3: ここで新たに取得はしない）。
    if (src.section_label) lines.push("掲載: " + src.section_label);
    return lines;
  }

  // ホバーの最終行に置く「文脈を見る」導線（§6 S1）。ホバーは①「これは何か」で
  // 完結するため、残り3問（位置づけ / 構成 / 導出）への出口を明示する。
  var MATERIAL_HOVER_CONTEXT_CTA = "▸ 文脈を見る（どこから来て、どこへ行くか）";

  function materialAnchorTooltipContent(item) {
    if (!item) return null;
    // IK-0584: 見出しの無い出典は内部 id を見出しにせず、引用の短い抜粋を使う。
    var label = item.title || item.label || item.caption ||
      (item.kind === "source" ? shortMaterialEvidenceSummary(item.summary) : "") ||
      item.figure_id || item.id || "";
    var body = equationExplanatoryLines(item, label).join("\n");
    // 文脈パネルを開ける種別（claim / equation）のときだけ導線を添える（fail-closed）。
    var cta = null;
    if (item.id && MATERIAL_ELEMENT_CONTEXT_TYPES.indexOf(item.kind) >= 0) {
      cta = { type: item.kind, id: String(item.id) };
    }
    // .inspect-tooltip-body は white-space: pre-wrap なので改行で足りる。
    // 数式は表示タイトルが常に非空（最悪「数式」）なので、説明材料が無いときに
    // ラベル単独の空箱を出さず IH8 の固定文へ落とす（§3.1。他 kind は従来どおり
    // タイトルのみの content を許容する）。
    if (item.kind === "equation" && !body) return null;
    if (!label && !body) return null;
    return { label: label, body: body, cta: cta };
  }

  // ツールチップ内の「文脈を見る」ボタン。クリック処理は既存の委譲リスナー
  // （initMaterialEvidenceChipDelegation の .ls-material-context-btn）が拾い、
  // openElementContextPopover へ流れる。ホバー時点では何も取得しない（EH3）。
  function materialTooltipContextCtaHtml(cta) {
    if (!cta) return "";
    return '<button type="button" class="ls-material-context-btn inspect-tooltip-context-btn"' +
      ' data-element-context-type="' + escHtml(cta.type) + '"' +
      ' data-element-context-id="' + escHtml(cta.id) + '">' +
      escHtml(MATERIAL_HOVER_CONTEXT_CTA) + '</button>';
  }

  // ラッチ対象の要素が属するチャンク（.material-chunk / .lecture-slide-text）の
  // data-chunk-id を逆引きする（method A の chunk_id フィールドに使う。無ければ ""）。
  function _closestChunkId(el) {
    var wrap = el && el.closest ? el.closest("[data-chunk-id]") : null;
    return wrap ? (wrap.getAttribute("data-chunk-id") || "") : "";
  }

  // ホバー中の教材アンカーにツールチップを表示する（IH1 出所チップ「📄 教材」・
  // IH7 数値非表示）。インスペクト ON 中・ピン留め中はホバーで新規表示しない
  // （インスペクトは UI 部品側の担当・ピンが優先, §4.1/§6.1）。
  function showMaterialTooltip(anchorEl, ref) {
    if (_inspectState.active) return;
    if (_latchState.pinned) return;
    _latchState.hoverRef = ref;
    _latchState.hoverEl = anchorEl;
    const tip = document.getElementById("inspect-tooltip");
    if (!tip) return;
    const entry = materialEvidenceChipItems[ref];
    const content = materialAnchorTooltipContent(entry && entry.item);
    tip.classList.add("material");
    // ✕（ピン留め解除ボタン）は常に埋め込むが、CSS が .pinned 修飾クラスの無いうちは
    // 非表示にする（ラッチ時に innerHTML を作り直さず classList.add("pinned") だけで
    // 見た目を切り替えられるようにするため）。
    tip.innerHTML =
      '<button type="button" class="inspect-tooltip-close" aria-label="ピン留めを解除">✕</button>' +
      '<div class="inspect-tooltip-source">📄 教材</div>' +
      (content
        ? (content.label ? '<div class="inspect-tooltip-title">' + escHtml(content.label) + '</div>' : '') +
          (content.body ? '<div class="inspect-tooltip-body">' + escHtml(content.body) + '</div>' : '') +
          materialTooltipContextCtaHtml(content.cta)
        // IH8: 表示できる説明が何も無い要素は固定事実文（捏造しない）。
        : '<div class="inspect-tooltip-body">この部分の説明はまだ用意されていません</div>');
    tip.hidden = false;
    _positionInspectTooltip(tip, anchorEl);
  }

  // マウスが離れたときの非表示。ピン留め中（§6.1）は消さない — 消せるのは ✕/Esc/送信のみ。
  function hideMaterialTooltip() {
    if (_latchState.pinned) return;
    const tip = document.getElementById("inspect-tooltip");
    if (tip && tip.classList.contains("material")) {
      tip.hidden = true;
      tip.innerHTML = "";
      tip.classList.remove("material");
    }
    _latchState.hoverRef = null;
    _latchState.hoverEl = null;
  }

  // 入力欄の最初のキーストローク（空→非空）/ 発話検知の瞬間に、その時点でホバー中
  // だった教材アンカーをラッチする（§6.1）。既にピン留め済みなら何もしない（ラッチ値は
  // 変わらない）。ホバー中でなければ何も起こらない（アンカー無しのままラダー第2位
  // 以降に落ちる）。
  function latchMaterialAnchorIfHovering() {
    if (_latchState.pinned) return;
    const ref = _latchState.hoverRef;
    const el = _latchState.hoverEl;
    if (!ref || !el) return;
    const kind = ref.split(":")[0];
    const id = ref.slice(kind.length + 1);
    const entry = materialEvidenceChipItems[ref];
    const content = materialAnchorTooltipContent(entry && entry.item);
    _latchState.pinned = true;
    _latchState.anchor = {
      element_id: id,
      element_type: materialAnchorElementType(kind),
      element_label: (content && content.label) || id,
      chunk_id: _closestChunkId(el),
      // 画面文脈アダプター Phase 4: data-evidence-ref の生 kind（component / claim /
      // equation / figure）。element_type（structure_anchor 語彙）では component と
      // claim の区別が落ちるため、送信ボディには使わず screen_context の種別解決にだけ使う。
      kind: kind,
    };
    const tip = document.getElementById("inspect-tooltip");
    if (tip) tip.classList.add("pinned");
  }

  // ✕ / Esc / 送信後の手動・自動クリア。DOM のツールチップも同時に消す
  // （IH3/IH5: 「ピンの可視状態」が唯一の真実源 — pinned を false にする瞬間に
  // 必ず不可視にもする。不可視のラッチ値を送信に使わせない）。
  function clearMaterialLatch() {
    _latchState.pinned = false;
    _latchState.anchor = null;
    _latchState.hoverRef = null;
    _latchState.hoverEl = null;
    const tip = document.getElementById("inspect-tooltip");
    if (tip) {
      tip.hidden = true;
      tip.innerHTML = "";
      tip.classList.remove("material", "pinned");
    }
  }

  function initMaterialHoverLatch() {
    // ホバー対象は data-evidence-ref 登録済み要素のみ（IH9。素の本文段落は対象外）。
    document.addEventListener("mouseover", function (e) {
      if (_inspectState.active) return;
      if (_latchState.pinned) return; // ラッチ後は別要素ホバーで新規ツールチップを出さない（§6.1）
      const el = e.target.closest("[data-evidence-ref]");
      if (!el) return;
      const ref = el.getAttribute("data-evidence-ref");
      if (!ref) return;
      showMaterialTooltip(el, ref);
    });
    document.addEventListener("mouseout", function (e) {
      if (_inspectState.active) return;
      if (_latchState.pinned) return; // ピン留め中はマウスが離れても消えない（§6.1）
      const el = e.target.closest("[data-evidence-ref]");
      if (!el) return;
      if (e.relatedTarget && el.contains(e.relatedTarget)) return;
      hideMaterialTooltip();
    });
    // ✕ ボタン: ピン留めの手動解除。
    document.addEventListener("click", function (e) {
      if (e.target.closest(".inspect-tooltip-close")) clearMaterialLatch();
    });
    // Esc: ピン留めの手動解除（インスペクトの Esc とは独立 — 排他なので競合しない）。
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && _latchState.pinned) clearMaterialLatch();
    });
  }

  // ── 記号の「直前の定義」（概念レジストリ P3-5）────────────────────────────
  // 正本: docs/features/concept_registry_design.md §7。
  // 教材の KaTeX 描画済み数式の中の記号トークンをタップすると、その位置より
  // **前**で最も近い定義の逐語をポップオーバーで出す（ScholarPhi 規則）。
  //
  // - 自動では出さない（タップのときだけ。IH9 / KR5 と同じ「本人の明示操作」原則）。
  // - **数値を出さない**（confidence / 件数 / 距離を描かない = KR6）。
  // - 既存の数式導線（[[equation:id]] カードの「文脈を見る」ボタン・ホバーツール
  //   チップ・テキスト選択の「ここについて質問」）とは競合しない: 対象は
  //   `.katex` の**内側**の記号トークンだけで、stopPropagation もしない。
  // - LLM を呼ばない（サーバ側も既存データの読みだけ）。

  // 記号として扱う文字（ラテン文字・ギリシャ文字・よく使う数学記号。1〜3文字）。
  const SYMBOL_TOKEN_RE = /^[A-Za-zͰ-Ͽ∂∇ℏÅ]{1,3}$/;

  function isSymbolTokenText(text) {
    return SYMBOL_TOKEN_RE.test(String(text || "").trim());
  }

  // 添字つきの記号（V_{cb} 等）は base + "_" + 添字 に組み直す。サーバ側の
  // normalize_key が "V_{cb}" と "V_cb" を同じキーに畳むので、この形で送れば
  // 記号レジストリの canonical_symbol と完全一致で当たる（部分一致はしない）。
  function symbolTextFromToken(token) {
    const base = String(token.textContent || "").trim();
    const parent = token.parentElement;
    if (!parent || !parent.classList || !parent.classList.contains("mord")) return base;
    const supsub = parent.getElementsByClassName("msupsub")[0];
    if (!supsub) return base;
    // IK-0869: msupsub の textContent は上付き（べき）と下付きを連結する（r^2 → "r_2"・
    // c_s^2 → "c_s2" と別の記号名を送っていた）。KaTeX は下付きを上付きより低い位置
    // （style.top が浅い負値）に置くので、上付きの段を落として下付きだけを添字にする。
    // 判別できない形はサーバが完全一致の後にべきを落として照合し直す（symbol_key_fallbacks）。
    const vlist = supsub.querySelector(".vlist");
    let sub = "";
    if (vlist && vlist.children && vlist.children.length) {
      Array.prototype.forEach.call(vlist.children, function (item) {
        const top = parseFloat((item.style && item.style.top) || "");
        if (!isNaN(top) && top > -2.8) sub += String(item.textContent || "");
      });
    } else {
      sub = String(supsub.textContent || "");
    }
    sub = sub.replace(/[\s​‌﻿]/g, "");
    return (base && sub) ? (base + "_" + sub) : base;
  }

  function hideSymbolLookupPopover() {
    const p = document.getElementById("symbol-lookup-popover");
    if (!p) return;
    p.hidden = true;
    p.innerHTML = "";
  }

  // サーバが解決済みの事実文をそのまま描く（フロントに文言を焼き込まない）。
  function renderSymbolLookupPopover(data, rect) {
    const p = document.getElementById("symbol-lookup-popover");
    if (!p) return;
    const facts = (data && data.facts) || [];
    const definition = data && data.definition;
    let html = '<div class="symbol-lookup-head">' +
      '<span class="symbol-lookup-symbol">' + escHtml((data && data.symbol) || "") + '</span>';
    if (data && data.scope_label) {
      html += '<span class="symbol-lookup-scope">' + escHtml(data.scope_label) + '</span>';
    }
    if (data && data.unit) {
      html += '<span class="symbol-lookup-scope">' + escHtml(data.unit) + '</span>';
    }
    html += '</div>';
    if (definition && definition.text) {
      // 第 25 周 第 9 波（IK-0571）: 原文の言語のままの定義の文には、サーバの原文の印を添える。
      html += '<div class="symbol-lookup-definition">' + escHtml(definition.text) +
        (definition.original_mark ? '<span class="original-text-mark" style="margin-left:4px;font-size:0.85em;opacity:0.75">' + escHtml(definition.original_mark) + '</span>' : '') +
        '</div>';
      // IK-0869: 式だけで定義された記号は、定義式の本文を数式として添える。
      if (definition.latex || definition.latex_withheld) {
        // IK-0977: 復元の印は教材・講義と同じ描き方（印と事実文はサーバの値）。
        // IK-1008: 壊れた復元（latex_withheld）は式として描かず事実文だけ（renderMaterialEquationBody）。
        html += '<div class="symbol-lookup-definition">' + (definition.reconstructed
          ? renderMaterialEquationBody(definition)
          : renderMaterialKatex(definition.latex, true)) + '</div>';
      }
      if (definition.equation_label) {
        html += '<div class="symbol-lookup-fact">' + escHtml(definition.equation_label) + '</div>';
      }
    }
    facts.forEach(function (fact) {
      html += '<div class="symbol-lookup-fact">' + escHtml(fact) + '</div>';
    });
    // IK-0893: 定義の文が無いとき、この論文の主張での使われ方（出所付き・定義ではない）。
    ((data && data.mentions) || []).forEach(function (mention) {
      if (!mention || !mention.text) return;
      // 第 25 周 第 7 波（IK-0571）: 原文の言語のままの例文には、サーバの原文の印を添える。
      html += '<div class="symbol-lookup-definition">「' + renderTextWithInlineMath(mention.text) + '」' +
        (mention.original_mark ? '<span class="original-text-mark" style="margin-left:4px;font-size:0.85em;opacity:0.75">' + escHtml(mention.original_mark) + '</span>' : '') +
        '</div>';
    });
    // IK-0870: 事実文が名指す式（番号の無い式も）を、呼び名と式本文で並べる。
    ((data && data.equations) || []).forEach(function (eq) {
      if (!eq || !(eq.latex || eq.latex_withheld)) return;
      html += '<div class="symbol-lookup-fact">' + escHtml(eq.name || "") + '</div>' +
        '<div class="symbol-lookup-definition">' + (eq.reconstructed
          ? renderMaterialEquationBody(eq)
          : renderMaterialKatex(eq.latex, true)) + '</div>';
    });
    if (data && data.concept_ref && data.concept_ref.name) {
      html += '<div class="symbol-lookup-concept">概念: ' + escHtml(data.concept_ref.name) + '（登録済み）</div>';
    }
    if (data && data.source) {
      html += '<div class="symbol-lookup-source">出典: ' + escHtml(data.source) + '</div>';
    }
    p.innerHTML = html;
    p.hidden = false;
    // 画面外へはみ出さない位置に寄せる（数値は描かない・位置だけの調整）。
    const width = p.offsetWidth || 320;
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
    p.style.left = Math.round(left) + "px";
    p.style.top = Math.round(rect.bottom + 6) + "px";
  }

  async function openSymbolLookup(token, symbolText) {
    if (!state.courseId) return;
    const chunkEl = token.closest ? token.closest("[data-chunk-id]") : null;
    const equationEl = token.closest ? token.closest("[data-equation-id]") : null;
    const params = new URLSearchParams({ symbol: symbolText });
    // 第 15 周: 表示中トピックの論文から定義を引く（別の論文の同名記号を出さない）。
    if (state.currentTopicId) params.set("topic_id", state.currentTopicId);
    if (equationEl) {
      const eqId = equationEl.getAttribute("data-equation-id") || "";
      if (eqId) params.set("equation_id", eqId);
    }
    if (chunkEl) {
      const chunkId = chunkEl.getAttribute("data-chunk-id") || "";
      if (chunkId) params.set("chunk_id", chunkId);
    }
    const rect = token.getBoundingClientRect();
    let data = null;
    try {
      const res = await apiFetch(
        "/learning/courses/" + encodeURIComponent(state.courseId) + "/symbols/lookup?" + params.toString()
      );
      if (!res.ok) return;
      data = await res.json();
    } catch (e) {
      return; // 取得できないときは何も出さない（fail-soft・推測で埋めない）
    }
    if (!data) return;
    if (!data.available) {
      // IK-0406: 何が無いのか（記号の登録が無い / 照会できる論文が無い）はサーバの
      // 事実文（data.facts）が正本。facts が空のときだけ従来の固定文へ縮退する。
      // 閉世界の正直さ（KR8）: 主語は常に「この論文」。分野レベルの不在は言わない。
      const serverFacts = Array.isArray(data.facts)
        ? data.facts.filter(function (f) { return typeof f === "string" && f; })
        : [];
      renderSymbolLookupPopover(
        {
          symbol: data.symbol || symbolText,
          facts: serverFacts.length
            ? serverFacts
            : ["この論文には、この記号の記述が見つかりませんでした。"],
        },
        rect
      );
      return;
    }
    renderSymbolLookupPopover(data, rect);
  }

  function initSymbolLookup() {
    if (document._symbolLookupWired) return;
    document._symbolLookupWired = true;
    document.addEventListener("click", function (e) {
      const target = e.target;
      if (!target || !target.closest) return;
      if (target.closest("#symbol-lookup-popover")) return; // ポップオーバー内は素通し
      const body = target.closest("#material-body");
      if (!body || !target.closest(".katex")) { hideSymbolLookupPopover(); return; }
      const token = target.closest(".mord, .mop");
      if (!token) { hideSymbolLookupPopover(); return; }
      const symbolText = symbolTextFromToken(token);
      if (!isSymbolTokenText(String(token.textContent || "").trim())) {
        hideSymbolLookupPopover();
        return;
      }
      openSymbolLookup(token, symbolText);
    });
    document.addEventListener("mousedown", function (e) {
      if (e.target && e.target.closest && e.target.closest("#symbol-lookup-popover")) return;
      hideSymbolLookupPopover();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") hideSymbolLookupPopover();
    });
  }

  // ── Input handling ─────────────────────────────────────────────────
  // 「教材に沿って質問」「自由に質問・探索」の2ボタンは廃止し「質問」1つに統合。
  // 事前に意図を選ばせず、常に RAG 検索を行った上で回答が何に基づくか
  // （教材/別の資料/モデル生成）を事後に判定してバッジ表示する（groundingBadge 参照）。
  // intent_mode 自体（on_path/explore）は寄り道の復帰導線のため内部的に残し、
  // 現在すでに寄り道中なら explore として送る（Enter キーと同じ判定）。
  function initInput() {
    const input = document.getElementById("chat-input");
    const btn = document.getElementById("send-btn");          // 質問（統合ボタン）
    const clearBtn = document.getElementById("chat-clear-btn");

    function sendWith(mode) {
      var text = input.value.trim();
      if (!text) return;
      // インスペクト・モード中の発話は無条件で usage_help ルートに確定する（§4.1）。
      // 通常チャット分岐（on_path/explore/discuss/書き直し）より手前で確定させる。
      // インスペクトはそのまま維持する（解除はクリック/Esc/ボタンのみ・連続質問できる）。
      if (_inspectState.active) {
        input.value = "";
        sendUsageHelpMessage(text);
        return;
      }
      if (mode === "on_path") Session.clearDetour();
      var payload = { intent_mode: mode };
      // discuss モード（論文と話す）: 予約疑似トピック中は on_path/explore の判定より
      // 優先して discuss 送信にする。スコープ選択状態をそのまま添える（DM1/DM2）。
      if (isDiscussMode()) {
        payload.intent_mode = "discuss";
        payload.discuss_scope = state.discussScope || "course_sources";
      }
      // 機能3: 書き直し中なら replace_message_id を添えて以降を差し替える
      if (state.editingMessageId) {
        var replaceId = state.editingMessageId;
        state.editingMessageId = null;
        hideEditIndicator();
        payload._replace_message_id = replaceId;
        sendMessage(text, payload);
        return;
      }
      sendMessage(text, payload);
    }

    function sendCurrent() { sendWith(Session.inDetour() ? "explore" : "on_path"); }

    // LLM 応答のストリーミング Phase 3-a（§5.1/§5.3）: 送信ボタンは生成中だけ
    // 「停止」に差し替わる（新しい帯・行を作らない）。停止ハンドラは送信ハンドラより
    // **先に**登録し、ストリーム中だけ stopImmediatePropagation で送信へ渡さない
    // （sendCurrent 自体は無改変 = Enter キーの挙動も従来どおり）。
    btn.addEventListener("click", function (e) {
      if (!_streamState.active) return;
      e.stopImmediatePropagation();
      abortChatStream();
    });
    btn.addEventListener("click", sendCurrent);
    if (clearBtn) clearBtn.addEventListener("click", clearChatHistory);
    // ❓ 使い方ボタン（学習UI再編 Phase 2, §4）: 押下は使い方インスペクト・モードの
    // ON/OFF トグルのみを行う。旧仕様（押下で即 typed usage_help 送信）はここでは
    // 行わない — インスペクト ON 中の発話（composer/音声）が sendUsageHelpMessage
    // 経由で usage_help ルートに確定する（sendWith / handleVoiceSegment 側で分岐）。
    const helpUsageBtn = document.getElementById("help-usage-btn");
    if (helpUsageBtn) {
      helpUsageBtn.addEventListener("click", function () {
        toggleInspectMode();
      });
    }
    // 🤖 気軽に話せる先生（ハンズフリー音声会話）
    const voiceBtn = document.getElementById("voice-mode-btn");
    if (voiceBtn) voiceBtn.addEventListener("click", toggleVoiceMode);
    const voiceClose = document.getElementById("voice-close");
    if (voiceClose) voiceClose.addEventListener("click", stopVoiceMode);

    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        sendCurrent();
      }
    });

    // 教材ホバー + ラッチ（学習UI再編 Phase 3, §6.1）: 入力欄の最初のキーストローク
    // （空→非空になる瞬間）でホバー中の教材アンカーをラッチする。入力欄を全消去
    // （非空→空）してもラッチは維持する（打ち直しで消えると煩わしいため）。クリアは
    // ✕/Esc/送信のみ（latchMaterialAnchorIfHovering / clearMaterialLatch 参照）。
    var _chatInputWasEmpty = true;
    input.addEventListener("input", function () {
      var isEmpty = input.value.length === 0;
      if (_chatInputWasEmpty && !isEmpty) latchMaterialAnchorIfHovering();
      _chatInputWasEmpty = isEmpty;
    });

    // 機能2: 対話に属する領域（チャット・入力・モードバー・音声パネル・出典ポップアップ等）の
    // 外側をクリックしたら、送信時に自動で畳んだ教材区画を元の比率に戻す。
    document.addEventListener("click", function (e) {
      if (!_matCollapse.active) return;
      if (e.target.closest("#chat-area, #chat-input, #send-btn, #help-usage-btn, #voice-mode-btn, #chat-clear-btn, #mode-bar, #voice-panel, #src-popup, #split-handle")) return;
      restoreMaterialRegion();
    });
  }

  // ============ ハンズフリー音声会話（気軽に話せる先生・casual モード） ============
  // MediaRecorder + WebAudio の無音検知で発話を区切り、Whisper 文字起こし →
  // casual チャット → 応答を TTS 再生、のループを回す。再生中はマイクを止める。
  // 応答の第1根拠チャンクをパネルに教材表示する（会話しながら教材が見える）。
  const VOICE_SILENCE_MS = 1400;      // 発話後この長さの沈黙で区切って送信
  const VOICE_MIN_SPEECH_MS = 400;    // これ未満の発話は物音とみなして破棄
  const VOICE_RMS_THRESHOLD = 0.015;  // 発話とみなす音量（RMS）
  const VOICE_IDLE_RESET_MS = 60000;  // 無発話でセグメントを作り直す（メモリ抑制）
  // N33: エラー定型文の TTS はこの間隔をあける（失敗が続くときに TTS 呼び出しを
  // 連打しない。間隔内はパネル表示のみに縮退）。
  const VOICE_ERROR_TTS_COOLDOWN_MS = 15000;
  const VOICE_ERROR_MESSAGE = "エラーが発生しました。もう一度どうぞ。";

  const voiceState = {
    active: false,
    stream: null,
    recorder: null,
    chunks: [],
    mimeType: "",
    audioCtx: null,
    analyser: null,
    vadTimer: null,
    speechDetected: false,
    speechStart: 0,
    silenceStart: 0,
    segmentStart: 0,
    busy: false,   // 文字起こし〜応答再生中（この間は区切り検知を止める）
    player: null,
    lastErrorTtsAt: 0,  // N33: エラー定型文 TTS の最終試行時刻
  };

  function setVoiceStatus(kind, label) {
    const el = document.getElementById("voice-status");
    if (!el) return;
    el.className = "voice-status" + (kind ? " " + kind : "");
    el.textContent = label;
  }

  function setVoiceTranscript(text) {
    const el = document.getElementById("voice-transcript");
    if (el) el.textContent = text || "";
  }

  // discuss モード（論文と話す）中はハンズフリー音声会話を使えない。音声経路は
  // intent_mode:"casual" 固定で送るため（handleVoiceSegment）、discuss 中に使うと
  //   - 画面のスコープ表示（このコースのソース論文）と実検索範囲（本人の全可視文書）が食い違う
  //   - out_of_source_notice が casual 分岐で抑制され、出所の正直さが落ちる（DM1）
  //   - 痕跡が casual として記録され、観測基盤の entry_mode='discuss' 集計から漏れる
  // という3点が同時に起きる。音声版 discuss は設計 §6.4（Phase 3）の非スコープなので、
  // ここでは開始を塞いで事実文を添えるだけに留める（fail-closed）。
  var VOICE_DISCUSS_UNAVAILABLE_NOTE = "音声会話は「順番に学ぶ」モードで利用できます。";
  var VOICE_BTN_DEFAULT_TITLE = "気軽に話せる先生とハンズフリーで会話";

  // 音声ボタンの有効/無効を現在のモードに合わせる。discuss 中に既にハンズフリー中
  // だった場合はその場でセッションを終了する（切替後も casual で送り続けさせない）。
  function updateVoiceAvailability() {
    var blocked = isDiscussMode();
    var btn = document.getElementById("voice-mode-btn");
    if (btn) {
      btn.disabled = blocked;
      btn.title = blocked ? VOICE_DISCUSS_UNAVAILABLE_NOTE : VOICE_BTN_DEFAULT_TITLE;
    }
    var note = document.getElementById("discuss-voice-note");
    if (note) note.hidden = !blocked;
    if (blocked && typeof voiceState !== "undefined" && voiceState.active) stopVoiceMode();
  }

  function toggleVoiceMode() {
    if (voiceState.active) stopVoiceMode();
    else startVoiceMode();
  }

  async function startVoiceMode() {
    // fail-closed: ボタンの disabled をすり抜けた経路（キーボード操作・古い DOM 状態）
    // でも discuss 中は開始させない。
    if (isDiscussMode()) {
      alert(VOICE_DISCUSS_UNAVAILABLE_NOTE);
      return;
    }
    if (!state.currentTopicId) {
      alert("トピックを選択してから音声会話を開始してください。");
      return;
    }
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      alert("このブラウザは録音に対応していません。Chrome または Edge をお試しください。");
      return;
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (_) {
      alert("マイクの使用が許可されていません。ブラウザのアドレスバーからマイクの許可を確認してください。");
      return;
    }
    voiceState.stream = stream;
    voiceState.mimeType = pickVoiceMimeType();
    voiceState.active = true;
    voiceState.busy = false;

    // 無音検知用の AnalyserNode（録音とは独立に音量だけを監視する）
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    voiceState.audioCtx = new AudioCtx();
    const source = voiceState.audioCtx.createMediaStreamSource(stream);
    voiceState.analyser = voiceState.audioCtx.createAnalyser();
    voiceState.analyser.fftSize = 2048;
    source.connect(voiceState.analyser);

    const panel = document.getElementById("voice-panel");
    if (panel) panel.classList.add("on");
    const btn = document.getElementById("voice-mode-btn");
    if (btn) btn.classList.add("active");
    setVoiceTranscript("");
    setVoiceStatus("listening", "聞いています… 話し終えると自動で送信されます");

    startVoiceSegment();
    voiceState.vadTimer = setInterval(voiceVadTick, 100);
  }

  function stopVoiceMode() {
    voiceState.active = false;
    if (voiceState.vadTimer) { clearInterval(voiceState.vadTimer); voiceState.vadTimer = null; }
    if (voiceState.recorder && voiceState.recorder.state !== "inactive") {
      voiceState.recorder.onstop = null;  // 終了時の残りセグメントは送信しない
      try { voiceState.recorder.stop(); } catch (_) { /* noop */ }
    }
    voiceState.recorder = null;
    if (voiceState.stream) {
      voiceState.stream.getTracks().forEach(function (t) { t.stop(); });
      voiceState.stream = null;
    }
    if (voiceState.audioCtx) { try { voiceState.audioCtx.close(); } catch (_) { /* noop */ } voiceState.audioCtx = null; }
    if (voiceState.player) { try { voiceState.player.pause(); } catch (_) { /* noop */ } voiceState.player = null; }
    const panel = document.getElementById("voice-panel");
    if (panel) panel.classList.remove("on");
    const material = document.getElementById("voice-material");
    if (material) { material.classList.remove("on"); material.innerHTML = ""; }
    const btn = document.getElementById("voice-mode-btn");
    if (btn) btn.classList.remove("active");
  }

  function pickVoiceMimeType() {
    const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"];
    for (const c of candidates) {
      if (window.MediaRecorder && MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(c)) return c;
    }
    return "";
  }

  function startVoiceSegment() {
    if (!voiceState.active || !voiceState.stream) return;
    voiceState.chunks = [];
    voiceState.speechDetected = false;
    voiceState.speechStart = 0;
    voiceState.silenceStart = 0;
    voiceState.segmentStart = Date.now();
    const opts = voiceState.mimeType ? { mimeType: voiceState.mimeType } : undefined;
    const rec = new MediaRecorder(voiceState.stream, opts);
    rec.ondataavailable = function (e) { if (e.data && e.data.size > 0) voiceState.chunks.push(e.data); };
    rec.onstop = function () { handleVoiceSegment(); };
    rec.start();
    voiceState.recorder = rec;
  }

  function voiceRms() {
    const analyser = voiceState.analyser;
    if (!analyser) return 0;
    const buf = new Float32Array(analyser.fftSize);
    analyser.getFloatTimeDomainData(buf);
    let sum = 0;
    for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
    return Math.sqrt(sum / buf.length);
  }

  function voiceVadTick() {
    if (!voiceState.active || voiceState.busy || !voiceState.recorder) return;
    const now = Date.now();
    const rms = voiceRms();
    if (rms >= VOICE_RMS_THRESHOLD) {
      if (!voiceState.speechDetected) {
        voiceState.speechDetected = true;
        voiceState.speechStart = now;
        setVoiceStatus("listening", "聞き取り中…");
        // 教材ホバー + ラッチ（§6.1）: 発話区間の開始でホバー中の教材アンカーをラッチする
        // （入力欄の最初のキーストロークと同じ扱い）。
        latchMaterialAnchorIfHovering();
      }
      voiceState.silenceStart = 0;
      return;
    }
    if (voiceState.speechDetected) {
      if (!voiceState.silenceStart) {
        voiceState.silenceStart = now;
      } else if (now - voiceState.silenceStart >= VOICE_SILENCE_MS) {
        // 会話の区切れ目: 発話が短すぎればセグメントを捨てて作り直す
        if (voiceState.silenceStart - voiceState.speechStart < VOICE_MIN_SPEECH_MS) {
          restartVoiceSegment();
        } else if (voiceState.recorder.state !== "inactive") {
          voiceState.busy = true;  // onstop → handleVoiceSegment で送信
          voiceState.recorder.stop();
        }
      }
    } else if (now - voiceState.segmentStart >= VOICE_IDLE_RESET_MS) {
      restartVoiceSegment();  // 長時間無発話: 録りっぱなしを避ける
    }
  }

  function restartVoiceSegment() {
    if (!voiceState.recorder) return;
    voiceState.recorder.onstop = null;  // 破棄（handleVoiceSegment を呼ばない）
    try { voiceState.recorder.stop(); } catch (_) { /* noop */ }
    startVoiceSegment();
  }

  async function handleVoiceSegment() {
    if (!voiceState.active) return;
    const blob = new Blob(voiceState.chunks, { type: voiceState.mimeType || "audio/webm" });
    voiceState.chunks = [];
    if (blob.size < 1000) { resumeVoiceListening(); return; }

    setVoiceStatus("thinking", "文字起こし中…");
    let text = "";
    let transcribeFailed = false;
    try {
      text = await transcribeVoiceBlob(blob);
    } catch (_) { transcribeFailed = true; }
    if (!voiceState.active) return;
    if (transcribeFailed) {
      // N33: サーバーエラーを無言で聞き取りに戻さない。短い定型文で知らせてから再開する。
      await voiceErrorFeedback(VOICE_ERROR_MESSAGE);
      if (voiceState.active) resumeVoiceListening();
      return;
    }
    if (!text) { resumeVoiceListening(); return; }  // 無音・聞き取れず（エラーではない）

    setVoiceTranscript("あなた: " + text);
    setVoiceStatus("thinking", "先生が考えています…");
    // fail-closed（DM1）: 文字起こし中に discuss モードへ切り替わっていたら
    // intent_mode:"casual" では送らない（スコープ表示と実検索範囲が食い違い、痕跡も
    // casual として記録されてしまう）。音声版 discuss は設計 §6.4 の非スコープ。
    if (isDiscussMode()) {
      setVoiceTranscript(VOICE_DISCUSS_UNAVAILABLE_NOTE);
      stopVoiceMode();
      return;
    }
    // インスペクト・モード中の発話は無条件で usage_help ルートに確定する（§4.1）。
    // ホバー/ツールチップ表示中だった UI アンカーがあれば ui_anchor として添える。
    const data = _inspectState.active
      ? await sendMessage(text, { support_action: "usage_help", ui_anchor: _inspectState.hoveredAnchorId || null })
      : await sendMessage(text, { intent_mode: "casual" });
    if (!voiceState.active) return;
    if (!data || !data.answer) {
      // N33: チャット失敗もエラーとして知らせる（sendMessage はエラー時 null を返す）。
      await voiceErrorFeedback(VOICE_ERROR_MESSAGE);
      if (voiceState.active) resumeVoiceListening();
      return;
    }

    // ヘルプルート（§1-3-7 音声フェイルソフト）: マニュアル節は chunk ではないため
    // /source-chunk/ を引けない。manual_citations が非空なら教材表示をスキップし
    // 回答読み上げのみにする。
    if (!data.manual_citations || data.manual_citations.length === 0) {
      showVoiceSourceMaterial(data.sources || []);
    }
    const spoken = await speakVoiceAnswer(data.answer);
    if (!spoken && voiceState.active) {
      // N33: TTS 自体が失敗しているのでパネル表示のみに縮退（TTS 再試行しない）。
      setVoiceTranscript("音声を再生できませんでした。回答はチャット欄に表示されています。");
    }
    if (voiceState.active) resumeVoiceListening();
  }

  // N33: ハンズフリー中のサーバーエラーを無言にしない。可能なら短い定型文を TTS で
  // 再生し、TTS 自体が失敗している場合はボイスパネルへの表示のみに縮退する。
  // 定型文 TTS は VOICE_ERROR_TTS_COOLDOWN_MS に1回までに抑え、失敗の連鎖で
  // TTS 呼び出しのループにならないようにする（再帰・自動再試行はしない）。
  async function voiceErrorFeedback(message) {
    if (!voiceState.active) return;
    setVoiceTranscript(message);
    const now = Date.now();
    if (voiceState.lastErrorTtsAt && now - voiceState.lastErrorTtsAt < VOICE_ERROR_TTS_COOLDOWN_MS) {
      return; // パネル表示のみに縮退
    }
    voiceState.lastErrorTtsAt = now;
    try {
      const res = await apiFetch("/learning/voice/speak", {
        method: "POST", body: JSON.stringify({ text: message }),
      });
      if (!res.ok) return; // パネル表示のみに縮退
      const audioB64 = (await res.json()).audio_base64 || "";
      if (!audioB64 || !voiceState.active) return;
      setVoiceStatus("speaking", "先生が話しています…");
      await new Promise(function (resolve) {
        const player = new Audio("data:audio/mp3;base64," + audioB64);
        voiceState.player = player;
        player.onended = resolve;
        player.onerror = resolve;
        player.play().catch(resolve);
      });
      voiceState.player = null;
    } catch (_) { /* パネル表示のみに縮退 */ }
  }

  function resumeVoiceListening() {
    voiceState.busy = false;
    setVoiceStatus("listening", "聞いています… 話し終えると自動で送信されます");
    startVoiceSegment();
  }

  async function transcribeVoiceBlob(blob) {
    const ext = (voiceState.mimeType || "").indexOf("mp4") >= 0 ? "mp4" : "webm";
    const form = new FormData();
    form.append("audio", blob, "speech." + ext);
    // apiFetch は Content-Type: application/json を強制するため multipart は素の fetch で送る
    const headers = {};
    if (state.token) headers["Authorization"] = "Bearer " + state.token;
    const res = await fetch(API + "/learning/voice/transcribe?language=ja", {
      method: "POST", headers: headers, body: form,
    });
    // N33: サーバーエラーは「無音（空文字）」と区別して throw する
    // （呼び出し側がエラーフィードバックを返せるように）。
    if (!res.ok) throw new Error("transcribe failed: " + res.status);
    const data = await res.json();
    return (data.text || "").trim();
  }

  // 応答を TTS で再生する。再生できたら true、TTS が使えない環境・失敗時は false
  //（N33: 呼び出し側がパネル表示のみへ縮退できるように成否を返す。テキストは残る）。
  async function speakVoiceAnswer(answerText) {
    let audioB64 = "";
    try {
      const res = await apiFetch("/learning/voice/speak", {
        method: "POST", body: JSON.stringify({ text: answerText }),
      });
      if (res.ok) audioB64 = (await res.json()).audio_base64 || "";
    } catch (_) { /* best-effort */ }
    if (!audioB64 || !voiceState.active) return false;
    setVoiceStatus("speaking", "先生が話しています…");
    await new Promise(function (resolve) {
      const player = new Audio("data:audio/mp3;base64," + audioB64);
      voiceState.player = player;
      player.onended = resolve;
      player.onerror = resolve;
      player.play().catch(resolve);
    });
    voiceState.player = null;
    return true;
  }

  // 応答の第1根拠チャンクをパネルに教材表示する（会話中に教材が画面に出る）。
  async function showVoiceSourceMaterial(sources) {
    const el = document.getElementById("voice-material");
    if (!el) return;
    const top = (sources || []).find(function (s) { return s && s.chunk_id; });
    if (!top) { el.classList.remove("on"); el.innerHTML = ""; return; }
    try {
      const res = await apiFetch(
        "/learning/courses/" + state.courseId + "/source-chunk/" + encodeURIComponent(top.chunk_id));
      if (!res.ok) return;
      const data = await res.json();
      el.innerHTML =
        '<div class="voice-material-title">📖 いま話している題材: ' +
        escHtml(data.source_title || top.source_title || "教材") +
        (data.section ? " · " + escHtml(data.section) : "") + "</div>" +
        renderMaterialChunk({ text: data.text, formulas: data.formulas, figures: data.figures });
      hydrateMaterialFigures(el);
      el.classList.add("on");
    } catch (_) { /* best-effort */ }
  }

  // ── Course selector (topbar dropdown) ───────────────────────────
  let _allCourses = []; // cached course list for re-render

  async function initCourseSelector() {
    const courses = await loadCourses();
    _allCourses = courses;

    const ownCourses = courses.filter(function (c) { return !c.is_enrollable; });
    const enrollableCourses = courses.filter(function (c) { return c.is_enrollable; });

    // No courses at all → empty state
    if (ownCourses.length === 0 && enrollableCourses.length === 0) {
      showNoCourseState();
      return;
    }

    // Resolve which course to load
    if (ownCourses.length > 0) {
      if (!state.courseId || !ownCourses.find(function (c) { return c.id === state.courseId; })) {
        state.courseId = ownCourses[0].id;
        localStorage.setItem("eg_course", state.courseId);
      }
    } else {
      state.courseId = null;
    }

    // Build <select> with optgroups
    renderCourseSelect(ownCourses, enrollableCourses);
    initCourseSelectHandler();

    // Load course if we have one
    if (state.courseId) {
      await loadAndRenderCourse();
    } else {
      showNoCourseState(enrollableCourses.length > 0);
    }
  }

  // IK-0407: 同じ題名のコースを見分けるための2行目（数値は描かない）。
  // 一覧 DTO（GET /api/learning/courses = LearningCourseOut）が持つ見分けの材料は
  // description だけなので、description が空なら何も返さない（推測で埋めない）。
  function courseSecondaryLine(c) {
    const desc = c && typeof c.description === "string" ? c.description.trim() : "";
    if (!desc) return "";
    const oneLine = desc.replace(/\s+/g, " ");
    return oneLine.length > 40 ? oneLine.slice(0, 40) + "…" : oneLine;
  }

  // 題名が一覧の中で重複しているか（重複しているときだけ select の選択肢に2行目を添える。
  // 重複していないコースの選択肢は従来どおり題名だけ — プルダウン幅を変えない）。
  function duplicatedCourseTitles(courses) {
    const seen = {};
    const dup = {};
    (courses || []).forEach(function (c) {
      const t = (c && c.title) || "";
      if (seen[t]) dup[t] = true;
      seen[t] = true;
    });
    return dup;
  }

  function courseOptionLabel(c, dupTitles) {
    const title = (c && c.title) || "";
    if (!dupTitles[title]) return title;
    const second = courseSecondaryLine(c);
    return second ? title + " — " + second : title;
  }

  function renderCourseSelect(ownCourses, enrollableCourses) {
    const select = document.getElementById("course-select");
    const dupTitles = duplicatedCourseTitles((ownCourses || []).concat(enrollableCourses || []));
    let html = "";

    if (ownCourses.length === 0 && enrollableCourses.length > 0) {
      html += '<option value="" disabled selected>受講するコースを選択...</option>';
    }

    // マイコース optgroup
    if (ownCourses.length > 0) {
      html += '<optgroup label="マイコース">';
      ownCourses.forEach(function (c) {
        const selected = c.id === state.courseId ? " selected" : "";
        // G4-D: description をホバーで見られるよう title 属性に入れる。
        const titleAttr = c.description ? ' title="' + escHtml(c.description) + '"' : "";
        html += '<option value="' + escHtml(c.id) + '"' + titleAttr + selected + '>' + escHtml(courseOptionLabel(c, dupTitles)) + '</option>';
      });
      html += '</optgroup>';
    }

    // 受講可能なコース optgroup
    if (enrollableCourses.length > 0) {
      html += '<optgroup label="新しく受講可能なコース">';
      enrollableCourses.forEach(function (c) {
        const titleAttr = c.description ? ' title="' + escHtml(c.description) + '"' : "";
        html += '<option value="enroll:' + escHtml(c.id) + '"' + titleAttr + '>' + escHtml(courseOptionLabel(c, dupTitles)) + '</option>';
      });
      html += '</optgroup>';
    }

    select.innerHTML = html;
  }

  // G1-5 / 指摘4: 受講登録の確認モーダル。タイトル＋description を提示し、キャンセル時は
  // select を元の値へ戻す（確認なし即時 enroll をやめる）。
  // callback(true) は enrollCourse を await する非同期関数を渡す想定。失敗（例外）時は
  // モーダルを閉じずにエラーを表示し、ボタンを再有効化して再試行できるようにする
  // （通信中は二重送信を防ぐため両ボタンを disabled にする）。
  function openEnrollConfirm(course, callback) {
    var existing = document.getElementById("enroll-confirm-overlay");
    if (existing) existing.remove();
    var overlay = document.createElement("div");
    overlay.id = "enroll-confirm-overlay";
    overlay.className = "check-overlay";
    var title = course ? (course.title || "") : "";
    var desc = course && course.description ? course.description : "";
    overlay.innerHTML =
      '<div class="check-box">' +
        '<div class="check-title">このコースを受講しますか？</div>' +
        '<div class="check-section">' + escHtml(title) + '</div>' +
        (desc ? '<div class="check-question">' + escHtml(desc) + '</div>' : '') +
        '<div id="enroll-confirm-error" class="enroll-confirm-error" hidden></div>' +
        '<div class="check-actions">' +
          '<button class="check-secondary" id="enroll-confirm-cancel">キャンセル</button>' +
          '<button class="check-primary" id="enroll-confirm-ok">受講する</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(overlay);
    var cancelBtn = document.getElementById("enroll-confirm-cancel");
    var okBtn = document.getElementById("enroll-confirm-ok");
    var errorEl = document.getElementById("enroll-confirm-error");
    var busy = false;
    function setBusy(next) {
      busy = next;
      cancelBtn.disabled = busy;
      okBtn.disabled = busy;
      okBtn.textContent = busy ? "受講手続き中…" : "受講する";
    }
    function showError(message) {
      errorEl.textContent = message;
      errorEl.hidden = false;
    }
    cancelBtn.addEventListener("click", function () {
      if (busy) return;
      overlay.remove();
      callback(false);
    });
    okBtn.addEventListener("click", async function () {
      if (busy) return;
      setBusy(true);
      errorEl.hidden = true;
      try {
        await callback(true);
        overlay.remove();
      } catch (err) {
        showError("受講登録に失敗しました。もう一度お試しください。" +
          (err && err.message ? "（" + err.message + "）" : ""));
        setBusy(false);
      }
    });
    overlay.addEventListener("click", function (e) {
      if (busy) return;
      if (e.target === overlay) {
        overlay.remove();
        callback(false);
      }
    });
  }

  function initCourseSelectHandler() {
    const select = document.getElementById("course-select");

    select.addEventListener("change", function () {
      const val = this.value;
      const prevVal = state.courseId || "";
      if (val.indexOf("enroll:") === 0) {
        // 未受講コース → 受講前に確認（G1-5）。キャンセル時・失敗時は select を元に戻す。
        const courseId = val.substring(7);
        const course = (_allCourses || []).find(function (c) { return c.id === courseId; });
        openEnrollConfirm(course, async function (confirmed) {
          if (confirmed) {
            try {
              await enrollCourse(courseId);
            } catch (err) {
              // 指摘4: 失敗時も select を元に戻し、再試行できるようにする
              // （openEnrollConfirm 側がエラー表示・ボタン再有効化を行う）。
              select.value = prevVal;
              throw err;
            }
          } else {
            select.value = prevVal;
          }
        });
      } else if (val && val !== state.courseId) {
        // マイコース → 切り替え
        switchCourse(val);
      }
    });
  }

  async function switchCourse(courseId) {
    state.courseId = courseId;
    localStorage.setItem("eg_course", courseId);
    // 受講登録の事実文（IK-0405）は、その登録直後の画面にだけ残す。
    showEnrollNotice("");

    // Clear current state
    state.currentTopicId = null;
    state.chatMessages = [];
    state.course = null;
    state.personalLayer = null;
    state.learningSupport = null;
    state.lastCheckCourseCompleted = false;

    // P2: 違和感/帰属候補ダイジェスト・関心痕跡は前のコースのものを残さない
    // （state 宣言時の初期値と同じ形に戻す）。
    state.interestTraces = null;
    state.tensionDigest = null;
    state.tensionDeferred = {};
    state.anchorDigest = null;
    state.anchorDeferred = {};
    state.anchorNotice = "";

    // 帰還の扉・欄外の印: 前コースの表示・キャッシュを持ち越さない
    // （return_door_design.md §2.1/§2.3。再取得は loadAndRenderCourse が行う）。
    hideReturnDoor();
    hideMarginMarkTip();
    marginMarksCache = { courseId: "", marks: null };
    renderMarginMarks();

    // Phase P-1: コース切替で「わたしの地図」のキャッシュ・表示状態を破棄させる。
    if (window.PersonalMap) window.PersonalMap.invalidate();
    // Phase P-3: 最上位「わたしの地図」も同様にキャッシュを破棄する（本人スコープの
    // コース横断ネットワークだが、コース切替のたびに古い表示を残さないよう揃える）。
    if (window.PersonalMapHome) window.PersonalMapHome.invalidate();
    state.personalMapSeen = false;
    // 知識ランドスケープ: コース切替で「論文の位置」のキャッシュ・トグル状態を破棄する
    // （前コースの配置を別コースの地図・出典タブに持ち越さない）。
    if (window.LandscapeLayer) window.LandscapeLayer.invalidate();
    // discuss モード（論文と話す）: コース切替で旧コースの discuss 内部状態
    // （無活動タイマー・往復回数・ctx.courseId）を持ち越さない。これを怠ると、
    // 旧コースでの discuss セッションの無活動タイムアウト（15分）が、切替後の
    // 別コース画面上で着地モーダルとして誤発火する。
    if (window.Discuss) window.Discuss.reset();
    // スコープ選択も持ち越さない。「閲覧できる周辺資料まで」は前のコースの文脈で
    // 選ばれた設定なので、別コースの初期状態としては既定（このコースのソース論文）に
    // 戻す（画面表示と実検索範囲を一致させる, DM1）。
    state.discussScope = "course_sources";

    // Re-render with clean state
    renderSidebar();
    renderChat();
    renderRightPanel();
    applyDiscussLayout();

    // Update select active state
    const ownCourses = _allCourses.filter(function (c) { return !c.is_enrollable; });
    const enrollableCourses = _allCourses.filter(function (c) { return c.is_enrollable; });
    renderCourseSelect(ownCourses, enrollableCourses);

    // Re-enable chat input
    setChatEnabled(true);

    // Load the new course data
    await loadAndRenderCourse();
  }

  // 指摘4: 失敗（非2xx・通信例外）を握りつぶさず throw する。呼び出し元
  // （openEnrollConfirm 経由の initCourseSelectHandler）がこれを捕捉して
  // select を復元し、再試行できる状態に戻す。
  async function enrollCourse(courseId) {
    const res = await apiFetch("/learning/courses/" + courseId + "/enroll", { method: "POST" });
    if (!res.ok) {
      let detail = "";
      try {
        const errBody = await res.json();
        detail = errBody && errBody.detail ? errBody.detail : "";
      } catch (_) { /* detail を JSON 化できない応答は detail なし扱い */ }
      throw new Error(detail || ("HTTP " + res.status));
    }
    const data = await res.json();
    // Refresh course list and switch to the new course
    const courses = await loadCourses();
    _allCourses = courses;
    await switchCourse(data.id);
    // IK-0405: 受講が成立した事実をサーバの事実文（notice）で一度だけ示す。
    // is_enrollable は登録後 false になり、それだけでは「受講できなかった」と読まれる。
    // 切替（switchCourse）の後に出す — 切替の冒頭で前の事実文を消すため。
    showEnrollNotice(data && data.enrolled ? data.notice : "");
    return true;
  }

  // 受講登録が成立した事実文（IK-0405）。本文はサーバ正本（label_vocab.COURSE_ENROLLED_NOTICE）を
  // textContent で素通しし、フロントに文言を焼き込まない。空なら何も出さない（fail-soft）。
  // 自動では消さない（タイマーを使わない）— 次のコース切替で消える。
  function showCourseEnrollmentNotice(courseId) {
    const row = (_allCourses || []).find(function (c) { return c && c.id === courseId; });
    const text = row && typeof row.enrollment_notice === "string" ? row.enrollment_notice : "";
    if (text) showEnrollNotice(text);
  }

  function showEnrollNotice(text) {
    const el = document.getElementById("course-enroll-notice");
    if (!el) return;
    const value = typeof text === "string" ? text.trim() : "";
    el.textContent = value;
    el.hidden = !value;
  }

  function showNoCourseState(hasEnrollable = false) {
    removeVersionNoticeBanner();
    hideReturnDoor(); // コースなし状態に前コースの扉を残さない
    const select = document.getElementById("course-select");
    if (!hasEnrollable) {
      select.innerHTML = '<option value="">コースなし</option>';
      select.disabled = true;
    } else {
      select.disabled = false; // 受講可能コースがあれば有効化しておく
    }

    var ca = document.getElementById("chat-area");
    if (hasEnrollable) {
      // G4-D: 受講可能コースの description をここでも見られるようにする（プルダウンの
      // title 属性はホバーでしか気づけないため）。
      var enrollable = (_allCourses || []).filter(function (c) { return c.is_enrollable; });
      var html = '<div class="no-course-empty">';
      html += '<div class="no-course-message" style="height:auto">左上のプルダウンから受講するコースを選択してください。</div>';
      if (enrollable.length > 0) {
        html += '<div class="no-course-list">';
        enrollable.forEach(function (c) {
          html += '<div class="no-course-item"><div class="no-course-item-title">' + escHtml(c.title) + '</div>';
          if (c.description) {
            html += '<div class="no-course-item-desc">' + escHtml(c.description) + '</div>';
          }
          html += '</div>';
        });
        html += '</div>';
      }
      html += '</div>';
      ca.innerHTML = html;
    } else {
      ca.innerHTML = '<div class="no-course-message">現在受講可能なコースはありません。<br>教員がコースを公開するまでお待ちください。</div>';
    }

    setChatEnabled(false);

    var sb = document.getElementById("sidebar");
    sb.innerHTML = '<div class="sb-hd">コース未選択</div>';
  }

  function setChatEnabled(enabled) {
    var input = document.getElementById("chat-input");
    var btn = document.getElementById("send-btn");
    var clearBtn = document.getElementById("chat-clear-btn");
    if (input) {
      input.disabled = !enabled;
      input.placeholder = enabled ? "質問や考えを入力…（Enterで送信）" : "コースを選択してください";
    }
    if (btn) btn.disabled = !enabled;
    if (clearBtn) clearBtn.disabled = !enabled || !state.currentTopicId || state.chatMessages.length === 0;
  }

  // V層（migration 037）: 受講中コースが削除予約されていれば猶予バナーを表示する。
  // 学習者は版に追従（opt-in 取り込みは教員向け）。fail-open: 取得失敗時は何もしない。
  async function showVersionNoticeBanner(courseId) {
    const existing = document.getElementById("vg-learner-banner");
    if (existing) existing.remove();
    let notice = null;
    try {
      const res = await apiFetch("/learning/courses/" + courseId + "/version-notice");
      if (res.ok) notice = await res.json();
    } catch (_) { return; }
    if (!notice || notice.lifecycle !== "pending_deletion") return;
    const when = notice.delete_purge_after ? new Date(notice.delete_purge_after) : null;
    const whenText = when && !isNaN(when.getTime())
      ? when.getFullYear() + "/" + (when.getMonth() + 1) + "/" + when.getDate()
      : "";
    const banner = document.createElement("div");
    banner.id = "vg-learner-banner";
    banner.style.cssText = "background:#fdecea;color:#8a1c1c;border:1px solid #e0a0a0;border-radius:6px;padding:10px 14px;margin:8px;font-size:13px";
    // whenText 欠落時に「近日中に以降に」とならないよう、期限の有無で語句を組み立てる。
    const lead = whenText ? (whenText + " 以降に") : "近日中に";
    banner.textContent = "このコースは" + lead +
      "削除される予定です。それまでは通常どおり学習できます。" +
      (notice.delete_reason ? "（理由: " + notice.delete_reason + "）" : "");
    // index.html に <main>/#app は無い。学習ビューの主カラム .mn に載せ、
    // コース離脱時（showNoCourseState / renderAuth）に確実に除去して他画面へ残さない。
    const host = document.querySelector(".mn") || document.querySelector(".app") || document.body;
    host.insertBefore(banner, host.firstChild);
  }

  function removeVersionNoticeBanner() {
    const b = document.getElementById("vg-learner-banner");
    if (b) b.remove();
  }

  async function loadAndRenderCourse() {
    const courseData = await loadCourse(state.courseId);
    if (!courseData) return;
    const progress = await loadProgress(state.courseId);

    // Issue #145: マスターデータと個人レイヤーを分離して管理する
    state.course = courseData.master;
    state.personalLayer = courseData.personal;
    loadLearningSupportContext();
    showVersionNoticeBanner(state.courseId);
    // IK-0945: 受講中のコースが新規の受講を受け付けなくなったときの事実文（サーバの
    // enrollment_notice をそのまま出す。受講者はこれまでどおり読める）。
    showCourseEnrollmentNotice(state.courseId);
    if (progress) state.course.progress = progress;

    const course = state.course;

    // Set initial topic to first in_progress topic
    const inProgress = (course.topics || []).find(function (t) { return t.status === "in_progress"; });
    state.currentTopicId = inProgress ? inProgress.id : (course.topics && course.topics.length > 0 ? course.topics[0].id : null);

    // Restore select state in case it was disabled by empty state
    const select = document.getElementById("course-select");
    if (select) select.disabled = false;

    renderSidebar();
    if (state.currentTopicId) {
      const [material, history] = await Promise.all([
        fetchTopicMaterial(state.courseId, state.currentTopicId),
        loadChatHistory(state.courseId, state.currentTopicId),
      ]);
      state.topicMaterial = material.chunks;
      state.topicMaterialNotice = material.notice;
      state.topicMaterialDocumentId = material.documentId || null;
      state.chatMessages = history;
    }
    renderChat();
    renderRightPanel();
    updateNextTopicBtn();
    refreshLectureAvailability();

    // 帰還の扉（return_door_design.md §2.1）: コース読込につき1回だけ取得する
    // （ポーリング禁止）。失敗・empty は何も出さない（fail-closed）。
    loadReturnDoor();
    // 欄外の印（同 §2.3）: 表示 ON のときだけ取得。OFF ならトグルの表示状態だけ更新する。
    if (isMarginMarksOn()) {
      loadMarginMarks();
    } else {
      renderMarginMarks();
    }
  }

  // ── Utilities ──────────────────────────────────────────────────────
  function escHtml(s) {
    if (!s) return "";
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  // クライアント側でメッセージ id を採番する。サーバへ送って永続履歴・関心痕跡に焼き込み、
  // 「この問いに戻る」で該当往復へジャンプできるようにする。
  function genMsgId() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "m-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
  }

  // 指定 id のチャットメッセージへスクロール＋一時ハイライトする。DOM に無ければ false。
  function jumpToChatMessage(msgId) {
    if (!msgId) return false;
    var elm = document.getElementById("msg-" + msgId);
    if (!elm) return false;
    elm.scrollIntoView({ behavior: "smooth", block: "center" });
    elm.classList.add("mg-highlight");
    setTimeout(function () { elm.classList.remove("mg-highlight"); }, 2400);
    return true;
  }

  // ── Logout ───────────────────────────────────────────────────────
  function initLogout() {
    var btn = document.getElementById("logout-btn");
    if (btn) {
      btn.addEventListener("click", function () {
        state.token = null;
        state.username = null;
        localStorage.removeItem("eg_token");
        localStorage.removeItem("eg_username");
        localStorage.removeItem("eg_course");
        // discuss モード（論文と話す）: ログアウトでも discuss 内部状態
        // （無活動タイマー・ctx.courseId 等）を残さない。
        if (window.Discuss) window.Discuss.reset();
        // コーパス回遊層: 前ユーザーの取得結果・議論の下書きを残さない（CR1 と同族の
        // fail-closed。可視集合はユーザーごとに違う）。
        if (window.CorpusSea) window.CorpusSea.invalidate();
        // 可視性6軸の事実文（DA3）: 前ユーザーの取得結果を残さない。
        if (window.DisclosureNote) window.DisclosureNote.invalidate();
        renderAuth();
      });
    }
  }

  // ── Role-based UI setup ───────────────────────────────────────────
  function setupRoleUI() {
    // Show username
    var usernameEl = document.getElementById("username");
    if (usernameEl) usernameEl.textContent = state.username || "";

    // 管理画面へのリンクは「研究の面を読める」人に出す（研究者ロール §9.3）。
    // 判定はサーバの応答（GET /api/me/capabilities）。ロール名 → できること の表を画面に持たない。
    // 学生はこの問い合わせをしない（リンクは出ない）。取得に失敗したら出さない。
    if (state.role && state.role !== "STUDENT" && !document.getElementById("admin-link")) {
      apiFetch("/me/capabilities")
        .then(function (res) { return res.ok ? res.json() : null; })
        .then(function (data) {
          var held = (data && Array.isArray(data.capabilities)) ? data.capabilities : [];
          if (held.indexOf("research.read") === -1) return;
          var topbarR = document.querySelector(".topbar-r");
          if (!topbarR || document.getElementById("admin-link")) return;
          var adminLink = document.createElement("a");
          adminLink.id = "admin-link";
          adminLink.href = "/admin.html";
          adminLink.textContent = held.indexOf("teach") === -1 ? "研究の画面へ" : "管理画面へ";
          adminLink.style.cssText = "color:var(--color-text-info);text-decoration:none;font-size:12px";
          var sep = document.createElement("span");
          sep.style.opacity = ".3";
          sep.textContent = "|";
          topbarR.insertBefore(sep, topbarR.firstChild);
          topbarR.insertBefore(adminLink, topbarR.firstChild);
        })
        .catch(function () {});
    }
  }

  // ── Groups (Issue #121) ────────────────────────────────────────────
  function initGroups() {
    var btn = document.getElementById("groups-btn");
    if (btn) btn.addEventListener("click", openGroupsModal);
  }

  async function loadInvitationBadge() {
    try {
      var res = await apiFetch("/me/invitations");
      if (!res.ok) return;
      var list = await res.json();
      var pending = (list || []).filter(function (i) { return i.status === "pending"; });
      var badge = document.getElementById("groups-badge");
      if (badge) {
        if (pending.length > 0) {
          badge.textContent = String(pending.length);
          badge.style.display = "";
        } else {
          badge.style.display = "none";
        }
      }
    } catch (_) { /* ignore */ }
  }

  function openGroupsModal() {
    if (document.getElementById("groups-overlay")) return;
    var overlay = document.createElement("div");
    overlay.id = "groups-overlay";
    overlay.className = "auth-overlay";
    overlay.innerHTML =
      '<div class="auth-box" style="width:440px;max-height:80vh;overflow-y:auto">' +
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px">' +
          '<h2 style="margin:0">グループ</h2>' +
          '<button id="groups-close" style="background:none;border:none;font-size:20px;cursor:pointer;color:var(--color-text-secondary)">&times;</button>' +
        '</div>' +
        '<div id="groups-invitations-section">' +
          '<div style="font-size:12px;font-weight:600;color:var(--color-text-secondary);margin-bottom:6px">招待</div>' +
          '<div id="groups-invitations-list" style="margin-bottom:14px;font-size:13px">読み込み中...</div>' +
        '</div>' +
        '<div>' +
          '<div style="font-size:12px;font-weight:600;color:var(--color-text-secondary);margin-bottom:6px">招待コードで参加</div>' +
          '<form id="groups-join-form" style="display:flex;gap:6px;margin-bottom:14px">' +
            '<input id="groups-join-code" type="text" placeholder="招待コード" style="flex:1;padding:8px 10px;border:0.5px solid var(--color-border-secondary);border-radius:8px;font-size:13px" required>' +
            '<button type="submit" style="padding:8px 14px;border-radius:8px;background:var(--color-text-info);color:#fff;border:none;cursor:pointer;font-size:13px">参加</button>' +
          '</form>' +
        '</div>' +
        '<div>' +
          '<div style="font-size:12px;font-weight:600;color:var(--color-text-secondary);margin-bottom:6px">参加中のグループ</div>' +
          '<div id="groups-my-list" style="font-size:13px">読み込み中...</div>' +
        '</div>' +
        '<div id="groups-status" style="margin-top:10px;font-size:12px;min-height:16px"></div>' +
      '</div>';
    document.body.appendChild(overlay);

    document.getElementById("groups-close").addEventListener("click", closeGroupsModal);
    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) closeGroupsModal();
    });
    document.getElementById("groups-join-form").addEventListener("submit", function (e) {
      e.preventDefault();
      var code = document.getElementById("groups-join-code").value.trim();
      if (code) joinGroupByCode(code);
    });

    refreshGroupsModal();
  }

  function closeGroupsModal() {
    var overlay = document.getElementById("groups-overlay");
    if (overlay) overlay.remove();
  }

  function setGroupsModalStatus(msg, isError) {
    var el = document.getElementById("groups-status");
    if (!el) return;
    el.textContent = msg || "";
    el.style.color = isError ? "var(--color-text-danger)" : "var(--color-text-success)";
  }

  async function refreshGroupsModal() {
    await Promise.all([renderInvitations(), renderMyGroups()]);
    loadInvitationBadge();
  }

  async function renderInvitations() {
    var container = document.getElementById("groups-invitations-list");
    if (!container) return;
    try {
      var res = await apiFetch("/me/invitations");
      if (!res.ok) { container.textContent = "読み込みに失敗しました"; return; }
      var invites = await res.json();
      var pending = (invites || []).filter(function (i) { return i.status === "pending"; });
      if (pending.length === 0) {
        container.innerHTML = '<div style="color:var(--color-text-tertiary)">保留中の招待はありません</div>';
        return;
      }
      var html = "";
      pending.forEach(function (inv) {
        html += '<div style="display:flex;justify-content:space-between;align-items:center;padding:8px;border:0.5px solid var(--color-border-secondary);border-radius:8px;margin-bottom:6px">';
        html += '<div><div style="font-weight:500">' + escHtml(inv.group_name || "(グループ)") + '</div>';
        html += '<div style="font-size:11px;color:var(--color-text-tertiary)">招待者: ' + escHtml(inv.inviter_username || "?") + '</div></div>';
        html += '<div style="display:flex;gap:4px">';
        html += '<button data-action="accept" data-id="' + escHtml(inv.id) + '" style="padding:4px 10px;border-radius:6px;background:var(--color-text-info);color:#fff;border:none;cursor:pointer;font-size:12px">承諾</button>';
        html += '<button data-action="decline" data-id="' + escHtml(inv.id) + '" style="padding:4px 10px;border-radius:6px;background:var(--color-background-secondary);color:var(--color-text-primary);border:0.5px solid var(--color-border-secondary);cursor:pointer;font-size:12px">辞退</button>';
        html += '</div></div>';
      });
      container.innerHTML = html;
      container.querySelectorAll("button[data-action]").forEach(function (b) {
        b.addEventListener("click", function () {
          respondInvitation(b.getAttribute("data-id"), b.getAttribute("data-action"));
        });
      });
    } catch (_) {
      container.textContent = "読み込みに失敗しました";
    }
  }

  async function renderMyGroups() {
    var container = document.getElementById("groups-my-list");
    if (!container) return;
    try {
      var res = await apiFetch("/groups");
      if (!res.ok) { container.textContent = "読み込みに失敗しました"; return; }
      var groups = await res.json();
      if (!groups || groups.length === 0) {
        container.innerHTML = '<div style="color:var(--color-text-tertiary)">参加中のグループはありません</div>';
        return;
      }
      var html = "";
      groups.forEach(function (g) {
        html += '<div style="padding:8px;border:0.5px solid var(--color-border-secondary);border-radius:8px;margin-bottom:6px">';
        html += '<div style="font-weight:500">' + escHtml(g.name) + '</div>';
        if (g.description) {
          html += '<div style="font-size:11px;color:var(--color-text-tertiary);margin-top:2px">' + escHtml(g.description) + '</div>';
        }
        html += '<div style="font-size:11px;color:var(--color-text-tertiary);margin-top:2px">ロール: ' + escHtml(g.my_role || "member") + '</div>';
        if (g.invite_code) {
          html += '<div style="font-size:11px;color:var(--color-text-tertiary);margin-top:2px">招待コード: <code>' + escHtml(g.invite_code) + '</code></div>';
        }
        html += '</div>';
      });
      container.innerHTML = html;
    } catch (_) {
      container.textContent = "読み込みに失敗しました";
    }
  }

  async function respondInvitation(invitationId, action) {
    try {
      var res = await apiFetch("/me/invitations/" + invitationId + "/" + action, { method: "POST" });
      if (!res.ok) {
        var err = await res.json().catch(function () { return {}; });
        setGroupsModalStatus(err.detail || "処理に失敗しました", true);
        return;
      }
      setGroupsModalStatus(action === "accept" ? "グループに参加しました" : "招待を辞退しました", false);
      await refreshGroupsModal();
      // New group → refresh course list so group-shared courses appear
      if (action === "accept") {
        var courses = await loadCourses();
        _allCourses = courses;
        var ownCourses = courses.filter(function (c) { return !c.is_enrollable; });
        var enrollableCourses = courses.filter(function (c) { return c.is_enrollable; });
        renderCourseSelect(ownCourses, enrollableCourses);
      }
    } catch (_) {
      setGroupsModalStatus("処理に失敗しました", true);
    }
  }

  async function joinGroupByCode(code) {
    try {
      var res = await apiFetch("/groups/join-by-code", {
        method: "POST",
        body: JSON.stringify({ invite_code: code }),
      });
      if (!res.ok) {
        var err = await res.json().catch(function () { return {}; });
        setGroupsModalStatus(err.detail || "参加に失敗しました", true);
        return;
      }
      setGroupsModalStatus("グループに参加しました", false);
      document.getElementById("groups-join-code").value = "";
      await refreshGroupsModal();
      var courses = await loadCourses();
      _allCourses = courses;
      var ownCourses = courses.filter(function (c) { return !c.is_enrollable; });
      var enrollableCourses = courses.filter(function (c) { return c.is_enrollable; });
      renderCourseSelect(ownCourses, enrollableCourses);
    } catch (_) {
      setGroupsModalStatus("参加に失敗しました", true);
    }
  }

  // ── Expose sendPrompt globally for inline onclick ──────────────────
  // 第2引数 payload は分野の地図 (Issue C-2) の構造化ペイロード
  // ({atlas_context: {node_id, level, skeleton_version, action, ...}}) などを
  // チャット API へそのまま引き渡すためのもの (自由文のみに依存しない)。
  window.sendPrompt = function (text, payload) {
    sendMessage(text, payload);
  };

  // discuss モード（論文と話す）: 開幕画面の「議論のきっかけ」（教員が承認した
  // 立場を求める問い）を **アシスタントの発話として** チャット欄へ置く。
  //
  // なぜ学習者の発話として送らないか（docs/features/discuss_dialogue_alignment_design.md
  // §3-1 / §4）: seed の body は「あなたはどう考えるか」を問う文なので、これを学習者
  // メッセージとして送ると AI は発話タイプ別ルール1（質問には即答・出し惜しみ禁止）で
  // その問いに自分で答えきってしまい、係留（学習者が先に立場を述べ、AI が revoice で
  // 言い直す）が起動しない。設計は「開幕の立場質問に**学習者が応答したら** AI は
  // 言い直しと確認だけを返す」と定めている。
  //
  // 履歴の扱い: sendMessage は `history: state.chatMessages.slice(0, -1)` を送り、
  // learning.py はその body.history を window_history 経由で LLM へ渡し、かつ
  // persist_chat_history が body.history を土台に UPSERT する。つまりここで積んだ
  // assistant ターンは (a) 次の学習者発話のときに「問い → 学習者の立場」の順で LLM に
  // 届き revoice が成立し、(b) その送信時にサーバ正本の履歴へも保存される。
  // 送信しなければ保存されない（＝画面上の下書きに留まる）。id を付けるので、
  // 書き直し（replace_message_id）・以降削除の truncate 境界計算とも整合する。
  // LLM は呼ばない（DM8）。着地判定の往復回数（Discuss.notifyActivity）も進めない
  // — 実際の往復はまだ起きていないため。
  window.discussPostSeedPrompt = function (text) {
    if (!isDiscussMode() || !text || state.sending) return;
    var msgs = state.chatMessages;
    var last = msgs.length ? msgs[msgs.length - 1] : null;
    // 未応答の注入ターンが末尾にあるだけなら差し替える（別のきっかけを続けて押した
    // ときに問いだけが積み上がるのを防ぐ）。
    if (last && last.role === "assistant" && last.discuss_prompt) msgs.pop();
    msgs.push({ role: "assistant", content: text, id: genMsgId(), discuss_prompt: true });
    renderChat();
    var input = document.getElementById("chat-input");
    if (input && !input.disabled) input.focus();
  };

  // discuss モード（論文と話す）Phase 2: 着地画面「このトピックで続きを学ぶ」用。
  // サイドバー二枚看板の goToSequentialLearning と異なり、既にトピック切替済み
  // （着地画面トリガー②発火後）の状態でも呼べるよう isDiscussMode() の制約を課さない。
  window.discussReturnToSequential = function () {
    var target = _defaultSequentialTopicId();
    if (target) selectTopic(target);
  };

  // ── Interactive Lecture Mode (Issue #66 / スライド同期 migration 040) ─────
  // lectureState.deck は全セグメントのスライドをフラット化した一覧で、再生・表示・
  // ナビゲーションはすべてこのデッキ基準で行う（§1 レクチャースライド同期設計）。
  // segments / currentSegmentIndex は互換のため残す（Session の detour 位置復帰などが
  // セグメント＝チャンク粒度で参照する）。
  const lectureState = {
    active: false,
    segments: [],
    currentSegmentIndex: 0,
    deck: [], // [{chunk_id, segment_index, slide_index, display_text, spoken_text, formulas, has_audio, duration_ms, language, segment_mode, previously_touched}]
    currentDeckIndex: 0,
    playing: false,
    audio: null,
    pausePositionMs: 0,
    highlightTimer: null,
    resizeTimer: null,
    loadingAudio: false, // TTS フェッチ中フラグ（連打による多重再生を防ぐ）
    readingSentence: -1, // 現在読み上げ中の文インデックス（-1 = 未設定）
    // レクチャー外科手術 案①（§15）: 質問のため一時停止中か（モードバーの再開導線を出す条件）。
    // 手動一時停止（プレイヤーバーの▶/⏸）とは区別しない — どちらも composer から
    // 質問を送れば再開できるので、同じ「一時停止中」表示で足りる。
    pausedForQuestion: false,
    // 是正 F3（六つのレンズ 提案1）: 本人が押した「短く聴く」で畳んでいる間だけ開いた
    // スライドのキー集合（chunk_id + ":" + slide_index）。畳みは表示だけの操作なので
    // 永続化しない（トグル自体の状態のみ localStorage）。
    openedFoldedSlides: new Set(),
  };

  // ── 「短く聴く」トグル（是正 F3 / 六つのレンズ 提案1）───────────────────
  // サーバは学習者の状態でレクチャー内容を変えない（省略・要約をしない）。
  // 「以前に触れた箇所」を畳むかどうかは本人が明示的に押すこのトグルだけが決める。
  // 既定 OFF。状態はコース単位の localStorage（`eg_precision_reading` /
  // `eg_margin_marks` と同型の許容例外。サーバに学習者設定テーブルを作らない）。
  function lectureCondensedStorageKey(courseId) {
    return "eg_lecture_condensed:" + (courseId || state.courseId || "");
  }

  function isLectureCondensedOn(courseId) {
    try {
      // 既定 OFF: 明示的に "1" のときだけ ON。
      return localStorage.getItem(lectureCondensedStorageKey(courseId)) === "1";
    } catch (_) {
      return false;
    }
  }

  function setLectureCondensedOn(on) {
    try {
      localStorage.setItem(lectureCondensedStorageKey(), on ? "1" : "0");
    } catch (_) { /* noop */ }
  }

  function lectureSlideKey(slide) {
    if (!slide) return "";
    return (slide.chunk_id || "") + ":" + (slide.slide_index || 0);
  }

  // このスライドが「いま畳まれている」か。畳むのは
  //   ①「短く聴く」が ON ②サーバが previously_touched の注記を付けた ③本人がまだ開いていない
  // の3条件が揃うときだけ。畳んでも中身は消さない（「開く」で開ける）。
  function isLectureSlideFolded(index) {
    if (!isLectureCondensedOn()) return false;
    var slide = lectureState.deck[index];
    if (!slide || !slide.previously_touched) return false;
    return !lectureState.openedFoldedSlides.has(lectureSlideKey(slide));
  }

  function updateLectureCondensedBtn() {
    var btn = document.getElementById("lecture-condensed");
    if (!btn) return;
    var on = isLectureCondensedOn();
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.classList.toggle("active", on);
  }

  function toggleLectureCondensed() {
    var next = !isLectureCondensedOn();
    setLectureCondensedOn(next);
    // 畳み直しは表示の切り替えなので、開いた記録は都度リセットする。
    lectureState.openedFoldedSlides = new Set();
    updateLectureCondensedBtn();
    if (!lectureState.active) return;
    stopPlayback();
    renderLectureStage();
    updateLectureControls();
  }

  // 畳まれた箇所の「開く」: そのスライドだけを開いて再描画する（設定は変えない）。
  function openFoldedLectureSlide() {
    var slide = lectureState.deck[lectureState.currentDeckIndex];
    if (!slide) return;
    lectureState.openedFoldedSlides.add(lectureSlideKey(slide));
    var wasPlaying = lectureState.playing;
    stopPlayback();
    renderLectureStage();
    updateLectureControls();
    if (wasPlaying) startPlayback();
  }

  // 現トピックに再生可能な音声があるかを確認し、レクチャーボタンの有効/無効を更新する。
  // 音声生成は管理画面のみで行う方針のため、ここでは生成は一切トリガーしない。
  async function refreshLectureAvailability() {
    state.topicHasAudio = false;
    state.topicStaleLanguage = false;
    state.topicHasSlides = false;
    state.topicLectureNote = "";
    updateLectureToggleAvailability();
    // discuss モード（論文と話す）は予約疑似トピックのためレクチャー音声の対象外。
    if (!state.courseId || !state.currentTopicId || isDiscussMode()) return;
    var requestedTopicId = state.currentTopicId;
    try {
      var res = await apiFetch(
        "/learning/lecture/courses/" + state.courseId + "/topics/" + requestedTopicId + "/audio-status"
      );
      if (res.ok) {
        var data = await res.json();
        // 取得中にトピックが切り替わっていたら結果を破棄する。
        if (state.currentTopicId === requestedTopicId) {
          state.topicHasAudio = !!data.has_audio;
          state.topicStaleLanguage = !!data.stale_language;
          // IK-0879: 音声ゼロでもスライドがあれば講義に入れる（全スライドをタイマー送り）。
          // 学習者経路から音声は作らない — 事実文はサーバの lecture_note をそのまま出す。
          state.topicHasSlides = (data.total_slides || 0) > 0;
          state.topicLectureNote = data.lecture_note || "";
        }
      }
    } catch (e) {
      /* 取得失敗時は無効化のまま（生成はさせない） */
    }
    updateLectureToggleAvailability();
  }

  function updateLectureToggleAvailability() {
    var btn = document.getElementById("lecture-toggle");
    if (!btn) return;
    // G4-L: 無効理由はツールチップだけでなく、ボタン近傍のインライン表示でも分かるようにする。
    var hint = document.getElementById("lecture-toggle-hint");
    // レクチャー再生中はトグル（テキストへ戻る）を常に許可する。
    // IK-0879: 入口の条件を再生側（音声の無いスライドはタイマー送り）と揃える。
    // 音声が 1 枚も無くても、スライドがあれば講義に入れる。
    var enabled = lectureState.active || state.topicHasAudio || state.topicHasSlides;
    btn.disabled = !enabled;
    // 学生に取れない操作（管理画面）を指示しない。文はサーバの lecture_note（事実文）。
    var note = state.topicLectureNote || "";
    if (enabled) {
      btn.classList.remove("disabled");
      // stale_language は表示のみ。
      btn.title = state.topicStaleLanguage
        ? "音声の言語が更新待ちです"
        : (state.topicHasAudio || lectureState.active ? "レクチャーモード切替" : (note || "レクチャーモード切替"));
      if (hint) {
        var showNote = !state.topicHasAudio && !lectureState.active && !!note;
        hint.hidden = !showNote;
        hint.textContent = showNote ? "🔇 音声未生成" : "";
        if (showNote) hint.title = note;
      }
    } else {
      btn.classList.add("disabled");
      btn.title = note || "";
      if (hint) { hint.hidden = !note; hint.textContent = note ? "講義なし" : ""; hint.title = note; }
    }
  }

  // 教材区画ヘッダ（②提示形式）のセグメント active 表示を lectureState.active に同期する。
  // 「📖 読む」「🎙 講義」双方のラベルは静的固定（テキストは書き換えない）で、
  // どちらが選択中かは .active クラスのみで示す。全画面ボタンは講義中のみ見せる。
  function syncMaterialFormatToggle() {
    var readBtn = document.getElementById("material-format-read");
    var lectureBtn = document.getElementById("lecture-toggle");
    if (readBtn) readBtn.classList.toggle("active", !lectureState.active);
    if (lectureBtn) lectureBtn.classList.toggle("active", lectureState.active);
    var fsBtn = document.getElementById("lecture-fullscreen-btn");
    if (fsBtn) {
      fsBtn.hidden = !lectureState.active;
      if (!lectureState.active) fsBtn.classList.remove("active");
    }
  }

  // 講義中はハンズフリー音声会話ボタンを無効化する（講義 TTS とマイクの二重音声を防ぐ）。
  // 講義終了で通常の title/有効状態へ復帰する。
  function updateVoiceModeBtnForLecture() {
    var voiceBtn = document.getElementById("voice-mode-btn");
    if (!voiceBtn) return;
    if (lectureState.active) {
      voiceBtn.disabled = true;
      voiceBtn.title = "講義の再生中は使えません（講義を終了してから）";
    } else {
      voiceBtn.disabled = false;
      voiceBtn.title = "気軽に話せる先生とハンズフリーで会話";
    }
  }

  // 講義を質問のために一時停止する（旧 openInterruptChat の一時停止ロジック）。
  // 通常 composer からの送信（sendMessage）とプレイヤーバーの「質問」ボタンの両方から呼ぶ。
  function pauseLectureForQuestion() {
    if (!lectureState.active) return;
    if (lectureState.playing) pausePlayback();
    lectureState.pausedForQuestion = true;
    renderModeBar();
  }

  // プレイヤーバーの「質問」ボタン: 講義を一時停止して通常 composer にフォーカスを移す
  // （第2 composer は廃止済みのため、ポップアップは開かない）。
  function focusChatForLectureQuestion() {
    pauseLectureForQuestion();
    var input = document.getElementById("chat-input");
    if (input) input.focus();
  }

  // 講義スライドの全画面表示（既定 OFF・任意）。教材ヘッダの「⛶ 全画面」から
  // .mn へ .lecture-fullscreen を付け外しし、下段（会話・composer）を一時的に隠す。
  function toggleLectureFullscreen() {
    var mn = document.querySelector(".mn");
    if (!mn) return;
    var on = mn.classList.toggle("lecture-fullscreen");
    var btn = document.getElementById("lecture-fullscreen-btn");
    if (btn) btn.classList.toggle("active", on);
    fitLectureSlideContent();
  }

  function initLectureMode() {
    var toggleBtn = document.getElementById("lecture-toggle");
    var readBtn = document.getElementById("material-format-read");
    var playBtn = document.getElementById("lecture-play");
    var prevBtn = document.getElementById("lecture-prev");
    var nextBtn = document.getElementById("lecture-next");
    var questionBtn = document.getElementById("lecture-question");
    var condensedBtn = document.getElementById("lecture-condensed");
    var fullscreenBtn = document.getElementById("lecture-fullscreen-btn");
    var nextTopicBtn = document.getElementById("next-topic-btn");

    if (toggleBtn) toggleBtn.addEventListener("click", toggleLectureMode);
    // 「📖 読む」側は講義中のみ意味を持つ（クリックで通常表示へ戻る）。
    if (readBtn) readBtn.addEventListener("click", function () {
      if (lectureState.active) deactivateLecture();
    });
    updateLectureToggleAvailability();
    if (playBtn) playBtn.addEventListener("click", togglePlayPause);
    if (prevBtn) prevBtn.addEventListener("click", prevSegment);
    if (nextBtn) nextBtn.addEventListener("click", nextSegment);
    // レクチャー外科手術 案①（§15）: 質問は通常 composer に一本化。プレイヤーバーの
    // 「質問」ボタンは一時停止して入力欄へフォーカスを移すだけ（第2 composer は廃止）。
    if (questionBtn) questionBtn.addEventListener("click", focusChatForLectureQuestion);
    // 「短く聴く」（是正 F3）: 本人の明示操作のみ。既定 OFF の表示を反映しておく。
    if (condensedBtn) condensedBtn.addEventListener("click", toggleLectureCondensed);
    updateLectureCondensedBtn();
    if (fullscreenBtn) fullscreenBtn.addEventListener("click", toggleLectureFullscreen);
    if (nextTopicBtn) nextTopicBtn.addEventListener("click", openCheckModal);

    // ウィンドウリサイズ時にスライドのフィット（フォント縮小/等比縮小）を再計算する。
    window.addEventListener("resize", function () {
      if (!lectureState.active) return;
      if (lectureState.resizeTimer) clearTimeout(lectureState.resizeTimer);
      lectureState.resizeTimer = setTimeout(function () {
        lectureState.resizeTimer = null;
        fitLectureSlideContent();
      }, 150);
    });

    // Esc で全画面スライド表示を解除する。
    document.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      var mn = document.querySelector(".mn");
      if (mn && mn.classList.contains("lecture-fullscreen")) toggleLectureFullscreen();
    });
  }

  // レクチャーモードを終了して通常表示へ戻す（トグル・トピック切替の両方から使う）。
  // レクチャー中は下段（チャット/ホワイトボード）と分割ハンドルを畳んでいるので、
  // ここでその畳み（.lecture-on）を解除し、専用UIの後片付けを行う。
  function deactivateLecture() {
    if (!lectureState.active) return;
    var lecturePlayer = document.getElementById("lecture-player");
    var mn = document.querySelector(".mn");

    lectureState.active = false;
    lectureState.pausedForQuestion = false;
    stopPlayback();
    if (mn) {
      mn.classList.remove("lecture-on");
      mn.classList.remove("lecture-fullscreen"); // 全画面は既定 OFF に戻す（次回開始時も既定 OFF）
    }
    syncMaterialFormatToggle();
    updateVoiceModeBtnForLecture();
    hideLectureSlideNotice();
    var banner = document.getElementById("lecture-complete-banner");
    if (banner) banner.remove();
    if (lecturePlayer) {
      lecturePlayer.classList.remove("visible");
      lecturePlayer.style.display = "";
    }
    renderModeBar();
    updateLectureToggleAvailability();
  }

  async function toggleLectureMode() {
    var lecturePlayer = document.getElementById("lecture-player");
    var mn = document.querySelector(".mn");

    if (lectureState.active) {
      deactivateLecture();
      return;
    }

    if (!state.courseId || !state.currentTopicId) return;

    // ハンズフリー音声会話とマイク/音声再生を奪い合うため、レクチャー開始時は止める。
    if (voiceState.active) stopVoiceMode();

    // スライドの無いトピックではレクチャーを開始しない。音声が無いだけなら開始し、
    // 全スライドをタイマー送りにする（IK-0879。音声生成は管理画面のみ — ここでは作らない）。
    if (!state.topicHasAudio && !state.topicHasSlides) {
      updateLectureToggleAvailability();
      return;
    }

    // Activate lecture mode（案①）。上段の教材区画（#material-region）だけをスライド
    // ステージ（#lecture-slide-stage）に差し替える。下段（会話・composer・分割ハンドル・
    // モードバー）は畳まず、講義中もそのまま使える。
    lectureState.active = true;
    lectureState.pausedForQuestion = false;
    if (mn) mn.classList.add("lecture-on");
    syncMaterialFormatToggle();
    updateVoiceModeBtnForLecture();
    if (lecturePlayer) lecturePlayer.classList.add("visible");

    // Ensure player is actually visible (override any CSS hiding)
    if (lecturePlayer) {
      lecturePlayer.style.display = "flex";
    }

    // Load lecture sequence with failsafe
    try {
      await loadLectureSequence();

      // 【追加・重要】シーケンス読み込み完了後、自動的に再生を開始する
      if (lectureState.deck && lectureState.deck.length > 0) {
        await startPlayback();
      }
    } catch (err) {
      // 読み込み失敗はステージにエラー表示済み（renderLectureStageMessage）。
      // レクチャーUIは開いたままにして、学習者がトグルで通常表示へ戻れるようにする。
    }
  }

  // ── レクチャーデッキ（スライド一覧）の構築 ───────────────────────
  // 全セグメントのスライドをフラット化した「デッキ」を作る。segment.slides が
  // 無い/空（旧バックエンド互換）の場合は、セグメント本文をそのまま1スライドに
  // 合成する（設計書 §Phase2 の防御的実装）。
  function buildLectureDeck(segments) {
    var deck = [];
    (segments || []).forEach(function (seg, segIdx) {
      var slides = (seg.slides && seg.slides.length) ? seg.slides : [{
        slide_index: 0,
        display_text: seg.text || seg.display_text || "",
        spoken_text: seg.spoken_text || "",
        formulas: seg.formulas || [],
        figures: seg.figures || [],
        has_audio: seg.has_audio,
        duration_ms: seg.duration_ms,
      }];
      slides.forEach(function (slide) {
        deck.push({
          chunk_id: seg.chunk_id,
          segment_index: segIdx,
          slide_index: slide.slide_index || 0,
          display_text: slide.display_text || "",
          spoken_text: slide.spoken_text || "",
          formulas: slide.formulas || seg.formulas || [],
          figures: slide.figures || seg.figures || [],
          has_audio: !!slide.has_audio,
          duration_ms: slide.duration_ms || 0,
          language: seg.language || "ja",
          segment_mode: seg.segment_mode || "full",
          // 注記フラグ（是正 F3）。サーバはこれで内容を変えない。畳むのは
          // 「短く聴く」が ON のときだけで、畳んだ箇所も「開く」で開ける。
          previously_touched: !!seg.previously_touched,
          // IK-0458: 受講画面と同じ evidence_items（セグメント単位）。スライド本文の
          // ![[component|claim|source:id]] を同じ規則で解決する材料。
          evidence_items: seg.evidence_items || [],
        });
      });
    });
    return deck;
  }

  // ── レクチャースライドの一時的な通知（音声準備中・警告など）─────────
  function showLectureSlideNotice(text, opts) {
    opts = opts || {};
    var notice = document.getElementById("lecture-slide-notice");
    if (!notice) return;
    notice.textContent = text;
    notice.classList.toggle("warn", !!opts.warn);
    notice.hidden = false;
  }

  function hideLectureSlideNotice() {
    var notice = document.getElementById("lecture-slide-notice");
    if (notice) notice.hidden = true;
  }

  // スライドが1枚も無い（読み込み失敗・レクチャーコンテンツ無し）ときだけ、
  // ステージ本体にメッセージを描画する（通常のスライド表示を上書きする用途には使わない）。
  function renderLectureStageMessage(text, opts) {
    opts = opts || {};
    var inner = document.getElementById("lecture-slide-inner");
    if (!inner) return;
    inner.style.fontSize = "";
    inner.style.transform = "";
    inner.innerHTML = '<div class="lecture-slide-message' + (opts.warn ? " warn" : "") + '">' + escHtml(text) + '</div>';
    var badge = document.getElementById("lecture-slide-noaudio");
    if (badge) badge.hidden = true;
  }

  async function loadLectureSequence() {
    hideLectureSlideNotice();
    renderLectureStageMessage("レクチャーを読み込み中…");

    try {
      var res = await apiFetch(
        "/learning/lecture/courses/" + state.courseId + "/topics/" + state.currentTopicId + "/sequence"
      );
      if (!res.ok) throw new Error("Failed to load sequence");
      var data = await res.json();
      lectureState.segments = data.segments || [];
      lectureState.deck = buildLectureDeck(lectureState.segments);
      lectureState.openedFoldedSlides = new Set();
      updateLectureCondensedBtn();
      lectureState.currentDeckIndex = 0;
      lectureState.currentSegmentIndex = lectureState.deck.length ? lectureState.deck[0].segment_index : 0;
      renderLectureStage();
      updateLectureControls();
    } catch (err) {
      renderLectureStageMessage("レクチャーシーケンスの読み込みに失敗しました。", { warn: true });
      throw err;
    }
  }

  // ── レクチャースライドステージ（表示の一本化）───────────────────
  // 現在デッキスライドの display_text を、通常閲覧ビューと同じ renderMaterialChunk
  // （Markdown + KaTeX + [[FORMULA_N]] / [[FIGURE_N]] 解決）で描画する。レンダラは
  // 複製しない（スライドを同形の疑似チャンク {text, formulas, figures} に包んで
  // 渡すだけの薄い適配）。
  function renderLectureStage() {
    var inner = document.getElementById("lecture-slide-inner");
    var badge = document.getElementById("lecture-slide-noaudio");
    if (!inner) return;
    // 新しく描画するたびに読み上げ追従状態はリセットする（DOM が作り直されるため）。
    lectureState.readingSentence = -1;
    hideLectureSlideNotice();

    if (!lectureState.deck.length) {
      renderLectureStageMessage("このトピックにはレクチャーコンテンツがありません。");
      return;
    }

    var slide = lectureState.deck[lectureState.currentDeckIndex];

    // 是正 F3: 「短く聴く」で畳んでいる箇所は、消さずに1行だけ残す。
    // 本人が「開く」を押せばその場で本文が出る（サーバは何も省いていない）。
    if (isLectureSlideFolded(lectureState.currentDeckIndex)) {
      inner.style.fontSize = "";
      inner.style.transform = "";
      inner.innerHTML = '<div class="lecture-folded">' +
        '<button type="button" class="lecture-folded-open" id="lecture-folded-open">前に触れた箇所（開く）</button>' +
        '</div>';
      var openBtn = document.getElementById("lecture-folded-open");
      if (openBtn) openBtn.addEventListener("click", openFoldedLectureSlide);
      if (badge) badge.hidden = true;
      return;
    }

    var pseudoChunk = { text: slide.display_text || "", formulas: slide.formulas || [], figures: slide.figures || [] };
    // IK-0458: 受講画面と同じ根拠の解決材料を渡す（component/claim は ⚓ チップ、
    // source/figure/equation はカード）。それでも引けない埋め込みは、内部 ID を出す
    // 「未解決」カードではなく何も描かない（学習者に内部 ID を見せない）。
    pseudoChunk.evidence_items = slide.evidence_items || [];
    pseudoChunk.drop_unresolved_embeds = true;
    inner.style.fontSize = "";
    inner.style.transform = "";
    // Phase 3（教材ホバー+ラッチ）: data-chunk-id は renderMaterialRegion の
    // .material-chunk と同じ用途（ラッチ時にどのチャンクへの注目かを拾う）。
    inner.innerHTML = '<div class="lecture-slide-text" data-chunk-id="' + escHtml(slide.chunk_id || "") + '">' +
      renderMaterialChunk(pseudoChunk) + '</div>';
    hydrateMaterialFigures(inner);

    if (badge) badge.hidden = !!slide.has_audio;

    fitLectureSlideContent();
    updateReadingHighlight(0);
  }

  // スライド本文をステージ高さに収める: まず基準フォントサイズから段階的に縮小し
  // （100% → 90% → 80% → 70%）、それでも収まらない場合は等比縮小（CSS transform
  // scale）で全文を1画面に収める（プレゼンテーションソフトと同じ挙動。隠さない）。
  var LECTURE_SLIDE_FONT_STEPS = [16, 14.4, 12.8, 11.2]; // 100% / 90% / 80% / 70% of 16px

  function fitLectureSlideContent() {
    var stage = document.getElementById("lecture-slide-stage");
    var inner = document.getElementById("lecture-slide-inner");
    if (!stage || !inner) return;
    inner.style.transform = "";
    var available = stage.clientHeight;
    if (!available) return;

    var fit = false;
    for (var i = 0; i < LECTURE_SLIDE_FONT_STEPS.length; i++) {
      inner.style.fontSize = LECTURE_SLIDE_FONT_STEPS[i] + "px";
      if (inner.scrollHeight <= available) { fit = true; break; }
    }
    if (!fit && inner.scrollHeight > available) {
      var ratio = available / inner.scrollHeight;
      inner.style.transform = "scale(" + Math.max(ratio, 0.01) + ")";
    }
  }

  // 描画済みスライド本文内のプレーンテキストを文単位の <span> に包む。
  // 音声再生位置に合わせて「読んでいるところ」を最小限ハイライトするための下ごしらえ。
  // KaTeX（数式）配下のテキストは対象外にして数式描画を壊さない。
  function annotateSentences(segEl) {
    if (!segEl || segEl.getAttribute("data-sentences-annotated")) return;

    var textNodes = [];
    var walker = document.createTreeWalker(segEl, NodeFilter.SHOW_TEXT, null);
    var node;
    while ((node = walker.nextNode())) {
      if (!node.nodeValue || !node.nodeValue.replace(/\s/g, "")) continue;
      var skip = false;
      var p = node.parentNode;
      while (p && p !== segEl) {
        if (p.nodeType === 1 && p.className && /katex|lecture-formula/.test(p.className)) {
          skip = true;
          break;
        }
        p = p.parentNode;
      }
      if (!skip) textNodes.push(node);
    }

    var idx = 0;
    textNodes.forEach(function (tn) {
      // 文末記号（。．！？!?）または改行までを1文とみなして分割（区切り文字は残す）。
      var pieces = tn.nodeValue.match(/[^。．！？!?\n]*[。．！？!?\n]+|[^。．！？!?\n]+$/g) || [tn.nodeValue];
      var frag = document.createDocumentFragment();
      pieces.forEach(function (piece) {
        if (piece === "") return;
        var span = document.createElement("span");
        span.className = "lecture-sentence";
        span.setAttribute("data-sentence", String(idx));
        span.textContent = piece;
        frag.appendChild(span);
        // 文末記号／改行で終わっていれば次の文へ。数式をまたぐ文は同一 idx を共有する。
        if (/[。．！？!?\n]\s*$/.test(piece)) idx++;
      });
      tn.parentNode.replaceChild(frag, tn);
    });

    segEl.setAttribute("data-sentences-annotated", "1");
  }

  // 音声再生の進捗（ratio: 0〜1）から、現在読み上げている文を推定してハイライトする。
  // 実際の word-level タイムスタンプは無いため、文の文字数比で近似する。表示と読み上げが
  // スライド単位で1:1ペアになったため、この近似でも実用精度になる（設計書 §6-3）。
  // ハイライトは表示中のスライド本文（#lecture-slide-inner）に直接適用する
  // （キャプションへの複製は廃止）。
  function updateReadingHighlight(ratio) {
    if (!lectureState.active) return;
    var inner = document.getElementById("lecture-slide-inner");
    if (!inner) return;
    var segEl = inner.querySelector(".lecture-slide-text");
    if (!segEl) return;

    annotateSentences(segEl);
    var spans = segEl.querySelectorAll(".lecture-sentence");
    if (!spans.length) return;

    // 文インデックスごとの重み（文字数）を集計する（数式をまたいだ文は合算される）。
    var weights = {};
    var maxIdx = 0;
    spans.forEach(function (s) {
      var i = parseInt(s.getAttribute("data-sentence"), 10) || 0;
      weights[i] = (weights[i] || 0) + (s.textContent ? s.textContent.length : 1);
      if (i > maxIdx) maxIdx = i;
    });

    var totalW = 0;
    for (var k = 0; k <= maxIdx; k++) totalW += weights[k] || 0;
    totalW = totalW || 1;

    var r = Math.max(0, Math.min(1, ratio || 0));
    var target = r * totalW;
    var cum = 0;
    var cur = 0;
    for (var j = 0; j <= maxIdx; j++) {
      cum += weights[j] || 0;
      if (target <= cum) { cur = j; break; }
      cur = j;
    }

    if (lectureState.readingSentence === cur) return; // 変化なし
    lectureState.readingSentence = cur;

    spans.forEach(function (s) {
      var i = parseInt(s.getAttribute("data-sentence"), 10) || 0;
      if (i === cur) s.classList.add("reading");
      else s.classList.remove("reading");
    });
  }

  // ── component/claim 引用チップ + 文脈ポップオーバー（component 根拠カード再設計）────
  // 設計書: docs/features/component_evidence_redesign.md。component/claim は本文を壊す
  // ブロックカードをやめ、内容を持たないインラインチップにする（それ自体が内容を持つ
  // equation/figure/source はブロックカードのまま維持する）。
  // 種別（kind）の表示名は element-vocab.js（window.ElementVocab）が正本。ここに独自辞書は
  // 持たず委譲する（docs/architecture/admin_ux_issues_2026-08-01.md §3.3 Phase 0）。
  // 未読み込み時はキー文字列へフォールバックする（fail-soft）。
  function materialEvidenceKindLabel(kind) {
    const vocab = window.ElementVocab;
    if (vocab && vocab.kindLabel) return vocab.kindLabel(kind);
    return kind == null ? "" : String(kind);
  }

  // supports.equations[].role（component_assembly 由来）の日本語バッジ。
  var MATERIAL_EVIDENCE_EQUATION_ROLE_LABELS = {
    input: "入力",
    intermediate: "中間",
    output: "出力",
    constraint: "制約",
    definition: "定義",
    linked: "関連",
  };

  // L層 LibraryEntry.standardization_status の日本語ラベル（Phase 2「共通部品として」面）。
  // 正本は backend/core/library/schema.py::STANDARDIZATION_STATUS_LABELS。
  // deliberation.js / admin.js の同語彙表とバイト一致させる
  // （固定は backend/tests/test_library_vocab_mirror.py）。
  var MATERIAL_LIBRARY_STATUS_LABELS = {
    standard: "標準",
    field_standard: "分野標準",
    emerging_common: "共通化しつつある",
    novel: "新規",
    unknown: "未評価",
  };

  // ── claim / equation の上位・下位文脈（learner element context, Phase 3）──────
  // GET /api/learning/courses/{courseId}/elements/{claim|equation}/{id}/context
  // の DTO を描くための語彙とキャッシュ。ITEM は
  // { id, element_type, label, relation_label, relation_status, navigable } のみで、
  // relation（内部語彙）・document_id・confidence は API 側で除去済み。
  var MATERIAL_ELEMENT_CONTEXT_TYPES = ["claim", "equation"];

  // 許可された element_type だけ API パスを組む（fail-closed。source / figure / component
  // からはこの API を呼ばない）。
  var MATERIAL_ELEMENT_CONTEXT_PATHS = {
    claim: "/elements/claim/",
    equation: "/elements/equation/",
  };

  // 裏付け状態（relation_status = source_backed / confirmed。candidate は API 側で除外）の
  // 段階ラベルとレーン見出しは、統一パーツカード（element-card.js）と語彙の正本
  // （element-vocab.js）が持つ。ここに辞書を持たない
  // （docs/architecture/admin_ux_issues_2026-08-01.md §3.2 P1/P2）。

  // ITEM.element_type（W層の内部語彙）→ 教材本文の data-evidence-ref の kind。
  // shared_part は教材本文に担体を持たないため意図的に含めない（ジャンプ不可）。
  var MATERIAL_ELEMENT_CONTEXT_REF_KINDS = {
    theory_component: "component",
    theory_claim: "claim",
    equation: "equation",
    figure: "figure",
  };

  var MATERIAL_ELEMENT_CONTEXT_UNAVAILABLE = "文脈情報はまだありません。";

  // トピック単位のメモリキャッシュ（"claim:id" → DTO）。トピック切替でクリアする。
  var materialElementContextCache = {};

  function clearMaterialElementContextCache() {
    materialElementContextCache = {};
  }

  // ── 統一パーツカード（編集不可バリアント）への配線 ──────────────────────────
  // 正本は frontend/public/js/element-card.js（window.ElementCard）。
  // docs/architecture/admin_ux_issues_2026-08-01.md §3.2 / §3.3 Phase 4。
  // 学習者側は VARIANT_READONLY 固定で、role/confidence の来歴・candidate 関係・
  // review_status・教員向けの操作行はカード側が構造的に描かない。
  // 加えて **呼び出し側でも dto に詰めない**（二重ガード。§3.2 の差分表）。
  // notes は教員向け運用語彙が混ざる余地があるため学習者カードには渡さない
  // （カードは dto.notes をそのまま描くので、渡さないことが唯一のガードになる）。

  // 学習者が実際に文脈 API を再フェッチできる element_type（旅の続きを開ける型）。
  // theory_claim / equation は claim・equation 文脈 API、theory_component は
  // component 文脈 API。それ以外（figure / section / thesis / derivation / symbol /
  // evidence / stage / part）は開き先が無いので navigable にしない（fail-closed）。
  var LEARNER_CARD_TRAVEL_TYPES = ["theory_claim", "theory_component", "equation"];

  // 公開語彙（API パスの claim / equation）→ W層内部語彙。カードの種別チップは
  // ElementVocab.elementTypeLabel（キーは backend の element_type）を引くため、
  // focus.element_type は内部語彙へ寄せる（"claim" のまま渡すと生キーが表示される）。
  var LEARNER_CARD_FOCUS_TYPES = {
    claim: "theory_claim",
    equation: "equation",
  };

  // カードの render と bind には**同一の opts** を渡さなければならない
  // （navigable チップは onCenter が設定されているときだけ描かれるため）。
  //
  // KaTeX に渡してよい文字列かのゲート（EC2）は **element-card.js が内製**する
  // （element_context_presentation_redesign.md §6 S3-5: admin=無ガードで赤いエラー /
  // W層=未注入で生 TeX / 学習=ガード付き、という3通りの壊れ方を1実装で終わらせる）。
  // ここに同じ判定を再実装しないこと — 素のレンダラをそのまま渡す。
  function learnerElementCardOpts(onCenter) {
    var card = window.ElementCard;
    return {
      variant: card ? card.VARIANT_READONLY : "readonly",
      escapeHtml: escHtml,
      renderMath: renderMaterialKatex,
      onCenter: typeof onCenter === "function" ? onCenter : null,
    };
  }

  function learnerElementCardHtml(dto, opts) {
    var card = window.ElementCard;
    if (!card || !card.render) return "";
    return card.render(dto, opts);
  }

  // render 済み DOM にイベントを張り、教材内ジャンプを添える。
  function bindLearnerElementCard(container, dto, opts) {
    var card = window.ElementCard;
    if (!card || !card.bind || !container) return;
    card.bind(container, dto, opts);
    augmentLearnerElementCardJumps(container, dto);
  }

  // ITEM を学習者カード用に射影する。candidate はサーバ側で除去済みだが呼び出し側でも
  // 落とし、navigable は「学習者が実際に開ける型か」で作り直す（W層の navigable は
  // 教員向けの可否なのでそのままでは契約が成立しない）。confidence 等は詰めない。
  //
  // DTO v2（element_context_presentation_redesign.md §4.1）で増えた
  // sublabel / qualifier / group / unresolved はそのまま透過する（区別材料なので
  // 学習者にも出す）。label_source は教員のみなので**詰めない**。
  function learnerElementCardItems(items) {
    var out = [];
    (items || []).forEach(function (item) {
      if (!item) return;
      if (item.relation_status === "candidate") return;
      // 式の詳細層（traceability）は学習者に出さない。サーバ射影でも除去されるが、
      // ここで落としておくことでカードの可視 ITEM 列と添字が完全に一致する
      // （教材内ジャンプが data-element-card-itemref で引けるための前提）。
      if (item.group === "operation") return;
      var id = item.id || "";
      out.push({
        id: id,
        element_type: item.element_type,
        label: item.label,
        sublabel: item.sublabel,
        qualifier: item.qualifier,
        group: item.group,
        unresolved: !!item.unresolved,
        relation_label: item.relation_label,
        relation_status: item.relation_status,
        navigable: !!item.navigable && !!id &&
          LEARNER_CARD_TRAVEL_TYPES.indexOf(item.element_type) >= 0,
      });
    });
    return out;
  }

  // 近傍チップの「旅」。押された ITEM の文脈 API を再フェッチし、同じポップオーバーの
  // 本体を差し替える（W層のパンくず中心移動と同じ発想。既存の「グラフで見る」内
  // ノードクリックと同じく、パンくずは持たずその場で置き換える）。再フェッチ口の無い
  // 型では何もしない（fail-soft）。
  function travelToElementContext(pop, body, item) {
    if (!pop || !body || !item || !item.id) return;
    var type = item.element_type;
    if (LEARNER_CARD_TRAVEL_TYPES.indexOf(type) < 0) return;
    body.innerHTML = '<div class="evidence-chip-popover-loading">読み込み中…</div>';
    if (type === "theory_component") {
      fetchComponentContextAndRender(pop, body, item.id, null);
      return;
    }
    fetchElementContextAndRender(pop, body, type === "equation" ? "equation" : "claim", item.id);
  }

  // カードは教材本文の存在を知らないため、mount 後に「教材内で見る」を該当行の直後へ
  // 差し込む（担体 [data-evidence-ref] が現在の DOM にある ITEM だけ。既存挙動を維持）。
  // ゾーン描画（DTO v2）では ITEM が元のレーン順に並ばないため、行 → ITEM の対応は
  // カードが全行に付ける data-element-card-itemref="lane:index" から引く
  // （index はカードの可視 ITEM 列 = learnerElementCardItems の結果と一致する）。
  function augmentLearnerElementCardJumps(container, dto) {
    if (!container || !container.querySelectorAll) return;
    var rows = container.querySelectorAll("[data-element-card-itemref]");
    for (var i = 0; i < rows.length; i++) {
      var parts = String(rows[i].getAttribute("data-element-card-itemref") || "").split(":");
      var items = (dto && dto[parts[0]]) || [];
      var item = items[parseInt(parts[1], 10)];
      if (!item) continue;
      var ref = materialElementContextJumpRef(item);
      if (!ref) continue;
      var row = rows[i];
      var anchorEl = (row.closest && (row.closest(".element-card-item-block") ||
        row.closest(".element-card-item-row"))) || row;
      if (!anchorEl.parentNode) continue;
      anchorEl.parentNode.insertBefore(buildMaterialJumpRow(ref), anchorEl.nextSibling);
    }
  }

  function buildMaterialJumpRow(ref) {
    // 行の体裁はカードの近傍行（.element-card-item）を借りる（CSS を増やさない）。
    var row = document.createElement("div");
    row.className = "element-card-item";
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "evidence-chip-context-jump-btn";
    btn.setAttribute("data-jump-ref", ref);
    btn.textContent = "教材内で見る";
    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      jumpToMaterialEvidenceRef(ref);
    });
    row.appendChild(btn);
    return row;
  }

  // チップ ref（"kind:id"）→ { item, resolver } のレジストリ。renderMaterialChunk は
  // 教材区画・出典ポップアップ・ボイスパネル・レクチャースライドの複数箇所から呼ばれるため、
  // クリック配線は document への委譲リスナー1本（initMaterialEvidenceChipDelegation）にし、
  // ここに登録された最新の item/resolver を都度引く。
  var materialEvidenceChipItems = {};

  function registerMaterialEvidenceChipEntry(ref, item, resolver) {
    materialEvidenceChipItems[ref] = { item: item, resolver: resolver || null };
  }

  var _materialEvidenceChipDelegationWired = false;
  function initMaterialEvidenceChipDelegation() {
    if (_materialEvidenceChipDelegationWired) return;
    _materialEvidenceChipDelegationWired = true;
    document.addEventListener("click", function (e) {
      // 数式ブロックカードの「文脈を見る」（claim/equation 文脈 API）。数式カード自体は
      // チップではないため、同じ委譲リスナー内で先に処理する。
      var ctxBtn = e.target && e.target.closest ? e.target.closest(".ls-material-context-btn") : null;
      if (ctxBtn) {
        e.preventDefault();
        e.stopPropagation();
        openElementContextPopover(
          ctxBtn,
          ctxBtn.getAttribute("data-element-context-type") || "",
          ctxBtn.getAttribute("data-element-context-id") || ""
        );
        return;
      }
      var chip = e.target && e.target.closest ? e.target.closest(".ls-material-evidence-chip") : null;
      if (!chip) return;
      var ref = chip.getAttribute("data-evidence-ref") || "";
      var entry = materialEvidenceChipItems[ref];
      if (!entry || !entry.item) return;
      openEvidenceChipPopover(chip, entry);
    });
  }

  // ── Material chunk renderer（教材スタジオプレビュー互換・レクチャースライドでも再利用）───
  function renderMaterialChunk(chunk) {
    var rawText = chunk.text || "";
    // IK-0458: レクチャーのスライドは引けない根拠埋め込みを何も描かない（内部 ID 非表示）。
    var dropUnresolvedEmbeds = !!chunk.drop_unresolved_embeds;
    var formulas = chunk.formulas || [];
    var formulaById = {};
    // IK-0944: 鍵は id を優先する。並び順の鍵（FORMULA_i）は id の鍵が無いときの救済だけ。
    // 講義のスライドの formulas はそのスライドが引く式の部分集合なので、並び順の鍵が
    // 後から id の鍵を上書きすると 2 枚目以降で別の式が差し込まれる。
    formulas.forEach(function (formula) {
      if (!formula || !formula.id) return;
      var normalizedId = normalizeMaterialEvidenceId(formula.id);
      formulaById[String(formula.id)] = formula;
      formulaById[normalizedId] = formula;
      formulaById["[[" + normalizedId + "]]"] = formula;
    });
    formulas.forEach(function (formula, idx) {
      if (!formula) return;
      var posKey = "FORMULA_" + idx;
      if (!Object.prototype.hasOwnProperty.call(formulaById, posKey)) formulaById[posKey] = formula;
      if (!Object.prototype.hasOwnProperty.call(formulaById, "[[" + posKey + "]]")) formulaById["[[" + posKey + "]]"] = formula;
    });

    // [[FIGURE_N]] プレースホルダ（セグメント内 1 始まり、chunk.figures 由来。
    // [[FORMULA_N]] と同方式）。figures が無い/空の payload では何も置換しない
    // （後方互換・防御的スキップ。設計書 Phase4 §7.2）。
    var figures = chunk.figures || [];
    var figureById = {};
    figures.forEach(function (figure, idx) {
      if (!figure) return;
      var placeholderId = "FIGURE_" + (idx + 1);
      figureById[placeholderId] = figure;
      figureById["[[" + placeholderId + "]]"] = figure;
      if (figure.figure_id) figureById[String(figure.figure_id)] = figure;
    });

    // 読み取り専用 evidence DTO（backend build_topic_evidence_items）。![[component:id]]
    // / ![[claim:id]] / ![[source:id]]（および数式・図の補助）を、そのトピックで公開済み
    // の参照だけから解決する。exact キー "kind:id" 優先、kind 取り違え時は同一 ID の
    // 別 kind へフォールバック（管理画面 lsEvidenceItemByRef と同一挙動。仕様として両画面
    // 一致させる）。chunk.evidence_items が無い呼び出し（出典ポップアップ等）では空。
    var evidenceByRef = {};
    var evidenceById = {};
    (chunk.evidence_items || []).forEach(function (item) {
      if (!item || !item.kind) return;
      var norm = normalizeMaterialEvidenceId(item.id);
      evidenceByRef[item.kind + ":" + norm] = item;
      if (!Object.prototype.hasOwnProperty.call(evidenceById, norm)) evidenceById[norm] = item;
      // 第 25 周 第 6 波（IK-1034）: 別名（source:summary 等）は解決の索引だけ（項目は 1 つ）。
      (item.alt_ids || []).forEach(function (altId) {
        var altNorm = normalizeMaterialEvidenceId(altId);
        if (!altNorm) return;
        if (!evidenceByRef[item.kind + ":" + altNorm]) evidenceByRef[item.kind + ":" + altNorm] = item;
        if (!Object.prototype.hasOwnProperty.call(evidenceById, altNorm)) evidenceById[altNorm] = item;
      });
    });
    function lookupEvidenceItem(kind, normId) {
      return evidenceByRef[kind + ":" + normId] || evidenceById[normId] || null;
    }

    // component の supports.equations / supports.claims を、同じチャンクの
    // formulas / evidence_items から解決するためのリゾルバ（チップのポップオーバーが
    // 後から参照する。設計書 §5.1「接続の説明文を見せる」の実装）。
    var chunkEvidenceResolver = {
      resolveEquation: function (rawId) {
        if (!rawId) return null;
        var norm = normalizeMaterialEvidenceId(rawId);
        var formula = formulaById[String(rawId)] || formulaById[norm] || formulaById["[[" + norm + "]]"];
        if (formula) return formula;
        var ev = lookupEvidenceItem("equation", norm);
        if (ev && (ev.latex || ev.plain_text)) return ev;
        return null;
      },
      resolveClaim: function (rawId) {
        if (!rawId) return null;
        return lookupEvidenceItem("claim", normalizeMaterialEvidenceId(rawId));
      },
    };

    var embedBlocks = [];
    var mathBlocks = [];
    var figureBlocks = [];
    function preserveMath(expr, display, formula) {
      var idx = mathBlocks.length;
      mathBlocks.push({ expr: expr, display: display, formula: formula || null });
      return "\x00MATERIAL_MATH_" + idx + "\x00";
    }
    function preserveEmbed(kind, id, inline) {
      var idx = embedBlocks.length;
      embedBlocks.push({ kind: kind, id: id, inline: inline });
      return "\x00MATERIAL_EMBED_" + idx + "\x00";
    }
    function preserveFigure(figure) {
      var idx = figureBlocks.length;
      figureBlocks.push(figure);
      return "\x00MATERIAL_FIGURE_" + idx + "\x00";
    }

    var preserved = normalizeMaterialLineBreaks(rawText);
    preserved = preserved.replace(/!\[\[equation:\s*\[\[([^\]]+)\]\]\s*\]\]/g, "![[equation:$1]]");
    preserved = preserved.replace(/\[\[equation:\s*\[\[([^\]]+)\]\]\s*\]\]/g, "[[equation:$1]]");
    preserved = preserved.replace(/!\[\[([a-z_]+):([^\]]+)\]\]/g, function (_m, kind, id) {
      return preserveEmbed(kind, id, false);
    });
    preserved = preserved.replace(/\[\[([a-z_]+):([^\]]+)\]\]/g, function (_m, kind, id) {
      return preserveEmbed(kind, id, true);
    });
    preserved = preserved.replace(/\[\[([^\[\]:]+)\]\]/g, function (m, id) {
      var formula = formulaById[m] || formulaById[id] || formulaById[normalizeMaterialEvidenceId(id)];
      if (formula) return preserveMath(formula.latex || formula.summary || id, true, formula);
      var figure = figureById[m] || figureById[id];
      if (figure) return preserveFigure(figure);
      return m;
    });
    preserved = preserved.replace(/\\\[([\s\S]+?)\\\]/g, function (_m, expr) {
      return preserveMath(expr, true);
    });
    preserved = preserved.replace(/\$\$([\s\S]+?)\$\$/g, function (_m, expr) {
      return preserveMath(expr, true);
    });
    preserved = preserved.replace(/\\\(([\s\S]+?)\\\)/g, function (_m, expr) {
      return preserveMath(expr, false);
    });
    preserved = preserved.replace(/\$([^\$\n]+?)\$/g, function (_m, expr) {
      return preserveMath(expr, false);
    });

    // 見出し(#..######)・箇条書き(- * +)・番号付きリスト(1. 1))・太字を
    // ブロック変換する。チャット本文と同じ mdBlocksToHtml を共有し、教材では
    // headingBase=1 で #→h2（従来の #/##/### → h2/h3/h4 を維持しつつ #### 以降にも対応）。
    var html = mdBlocksToHtml(escHtml(preserved), function (s) {
      return s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    }, 1);

    html = html.replace(/\x00MATERIAL_MATH_(\d+)\x00/g, function (_m, idx) {
      var block = mathBlocks[parseInt(idx, 10)];
      // IK-0977: 本文に書き写された式でも、サーバが元の式の記録から引き直した復元の印
      // （reconstructed_mark / reconstructed_note）を式カードと同じ描き方で添える。
      if (block && block.formula && block.formula.reconstructed &&
          (block.formula.latex || block.formula.latex_withheld)) {
        return renderMaterialEquationBody(block.formula);
      }
      return block ? renderMaterialKatex(block.expr, block.display) : "";
    });
    html = html.replace(/\x00MATERIAL_EMBED_(\d+)\x00/g, function (_m, idx) {
      var embed = embedBlocks[parseInt(idx, 10)];
      if (!embed) return "";
      var embedId = normalizeMaterialEvidenceId(embed.id);
      var evidenceItem = lookupEvidenceItem(embed.kind, embedId);
      if (embed.kind === "equation") {
        // 数式は既存専用描画（LaTeX → plain_text → raw_text）を維持しつつ、
        // formulas に無い ID も evidence_items（管理画面と同じ根拠リンク由来）で裏付ける。
        var formulaObj = formulaById[String(embed.id)] || formulaById[embedId] || null;
        // Phase 3（教材ホバー+ラッチ, §5.1）: ツールチップは新規 API/LLM を呼ばず、
        // 既にここにある evidence_item / formula をそのまま登録するだけ（IH2）。
        registerMaterialEvidenceChipEntry("equation:" + embedId, evidenceItem || formulaObj, null);
        var formula = formulaObj ||
          (evidenceItem && (evidenceItem.latex || evidenceItem.plain_text || evidenceItem.raw_text) ? evidenceItem : null);
        var body = renderMaterialEquationBody(formula);
        if (body) {
          // 数式カードの隅に控えめな「文脈を見る」（claim/equation 文脈 API）。
          // 自動では開かない・数式が多い教材でも本文の邪魔をしない小さなボタンに留める。
          // data-equation-id は記号の「直前の定義」（概念レジストリ P3-5）が
          // タップ位置として送る担体（純粋な追加属性・既存の描画には影響しない）。
          return '<span class="ls-material-embed ls-material-formula-only" data-evidence-ref="equation:' + escHtml(embedId) + '"' +
            ' data-equation-id="' + escHtml(embedId) + '">' +
            body +
            renderMaterialElementContextButton("equation", embedId) +
          '</span>';
        }
        // 本体（LaTeX/reading/原文）が無い数式埋め込みは、学習者には不安を与える
        // 赤いエラーカードではなく、落ち着いた「準備中」表示にする。直前の本文に式の
        // 説明（- ラベル: 意味）が出ているため、ここでは控えめな注記に留める。
        return '<span class="ls-material-embed ls-material-formula-pending"' +
          ' data-evidence-ref="equation:' + escHtml(embedId) + '"' +
          ' title="この数式は本文を準備中です（' + escHtml(embedId || "数式") + '）">' +
          '数式は準備中です' +
        '</span>';
      }
      if (embed.kind === "figure") {
        // 通常 ![[figure:id]] は backend が [[FIGURE_N]] に解決済み（figures 経由で
        // 認可付き画像配信）。ここに来るのは未配信の figure_id のみ。evidence_items に
        // caption があれば、画像なしの読み取りカードを出す（新たな画像取得経路は作らない）。
        if (evidenceItem && evidenceItem.kind === "figure") {
          // Phase 3: 図カード（画像なし・caption のみ）もホバー対象にする（IH2: 既存データのみ）。
          registerMaterialEvidenceChipEntry("figure:" + embedId, evidenceItem, null);
          return '<span class="ls-material-embed ls-material-evidence-card" data-evidence-ref="figure:' + escHtml(embedId) + '">' +
            '<span class="ls-material-embed-kind">' + escHtml(materialEvidenceKindLabel("figure")) + '</span>' +
            '<strong>' + escHtml(evidenceItem.title || ("図: " + (evidenceItem.caption || embedId))) + '</strong>' +
            '<span class="ls-material-embed-summary">' + escHtml(shortMaterialEvidenceSummary(evidenceItem.caption || evidenceItem.summary) || "この図の画像は現在配信対象ではありません。") + '</span>' +
          '</span>';
        }
        return renderMaterialMissingEmbed(embed, embedId);
      }
      // component / claim: それ自体は内容を持たない引用チップにする（設計書 §3 方向A）。
      // クリックで文脈ポップオーバー（この論文での位置づけ・下位接続・「詳しく見る」）を
      // 開く。解決できない場合のみ従来どおり未解決カードに留める。
      if (embed.kind === "component" || embed.kind === "claim") {
        if (evidenceItem) {
          return renderMaterialEvidenceChip(embed.kind, embedId, evidenceItem, chunkEvidenceResolver);
        }
        return renderMaterialMissingEmbed(embed, embedId);
      }
      // source: 原文抜粋・数式引用などそれ自体が内容を持つ埋め込みなのでブロックカードを
      // 維持する。role/confidence（パイプライン照合の来歴メタデータ）は学習UIには出さない
      // （admin 側のみで表示する。設計書 §7 受け入れ基準）。
      if (evidenceItem) {
        // Phase 3: 出典（source）カードもホバー対象にする（IH2: 既存データのみ）。
        registerMaterialEvidenceChipEntry(embed.kind + ":" + embedId, evidenceItem, null);
        var cardBody = evidenceItem.latex
          ? '<span class="ls-material-embed-summary ls-material-embed-formula">' + renderMaterialKatex(evidenceItem.latex, true) + '</span>'
          : '<span class="ls-material-embed-summary">' + escHtml(shortMaterialEvidenceSummary(evidenceItem.summary) || "この教材要素に紐づく根拠です。") + '</span>';
        // IK-0584: 見出し（title）が無い出典は見出しを描かず引用だけを出す（内部 id を
        // 見出しの代わりにしない）。見出しが引用と同じ文なら二重に描かない（旧データの防衛）。
        var cardTitle = String(evidenceItem.title || "").trim();
        if (cardTitle && cardTitle.replace(/\s+/g, " ") === String(evidenceItem.summary || "").trim().replace(/\s+/g, " ")) {
          cardTitle = "";
        }
        return '<span class="ls-material-embed ls-material-evidence-card" data-evidence-ref="' + escHtml(embed.kind + ":" + embedId) + '">' +
          '<span class="ls-material-embed-kind">' + escHtml(materialEvidenceKindLabel(evidenceItem.kind)) + '</span>' +
          (cardTitle ? '<strong>' + escHtml(cardTitle) + '</strong>' : '') +
          cardBody +
        '</span>';
      }
      return renderMaterialMissingEmbed(embed, embedId);
    });

    // IK-0458: drop_unresolved_embeds のとき、未解決カード（kind:id を出す）を取り除く。
    // 未解決カードの文字列は renderMaterialMissingEmbed の出力そのものなので、同じ関数で
    // 組み直した文字列を完全一致で外す（解決規則を二重に書かない）。
    if (dropUnresolvedEmbeds) {
      embedBlocks.forEach(function (embed) {
        if (!embed) return;
        var missingHtml = renderMaterialMissingEmbed(embed, normalizeMaterialEvidenceId(embed.id));
        html = html.split(missingHtml).join("");
      });
    }

    html = html.replace(/\x00MATERIAL_FIGURE_(\d+)\x00/g, function (_m, idx) {
      var figure = figureBlocks[parseInt(idx, 10)];
      return figure ? renderMaterialFigureCard(figure) : "";
    });

    return html || "";
  }

  // 本当に未解決の参照は、ID・種別を含む控えめなフォールバック表示を維持する
  // （教材画面全体を壊さない。管理画面の同種フォールバックと文言を揃える）。
  function renderMaterialMissingEmbed(embed, embedId) {
    return '<span class="ls-material-embed ls-material-evidence-card ls-material-missing" data-evidence-ref="' + escHtml(embed.kind + ":" + embedId) + '">' +
      '<span class="ls-material-embed-kind">未解決</span>' +
      '<strong>' + escHtml(embed.kind + ":" + embed.id) + '</strong>' +
      '<span class="ls-material-embed-summary">このIDに対応する教材要素を取得できませんでした。</span>' +
    '</span>';
  }

  // 根拠カードの summary を読み取りやすい長さに丸める（管理画面 lsShortSummary(260) 相当）。
  function shortMaterialEvidenceSummary(text) {
    var t = String(text == null ? "" : text).replace(/\s+/g, " ").trim();
    return t.length > 260 ? t.slice(0, 260).trim() + "..." : t;
  }

  // 教材本文中の component/claim 引用チップ本体。ブロックカードにはしない
  // （内容を持たない出典アンカーのため。設計書 §3 方向A）。
  function renderMaterialEvidenceChip(kind, embedId, evidenceItem, resolver) {
    var ref = kind + ":" + embedId;
    registerMaterialEvidenceChipEntry(ref, evidenceItem, resolver);
    // 第 25 周 第 7 波（IK-0571 の studio 側）: 表示名（display_label = 親 unit の日本語の見出し）を
    // 優先し、表示する名前が原文の言語のままならサーバの原文の印を添える（翻訳しない）。
    var label = evidenceItem.display_label || evidenceItem.title || evidenceItem.label || evidenceItem.id || embedId;
    return '<button type="button" class="ls-material-evidence-chip" data-evidence-ref="' + escHtml(ref) + '" data-evidence-kind="' + escHtml(kind) + '">' +
      '<span class="ls-material-evidence-chip-icon">⚓</span>' +
      '<span class="ls-material-evidence-chip-label">' + escHtml(label) + '</span>' +
      (evidenceItem.title_original_mark
        ? '<span class="original-text-mark" style="margin-left:4px;font-size:0.85em;opacity:0.75">' + escHtml(evidenceItem.title_original_mark) + '</span>'
        : '') +
    '</button>';
  }

  // 教材本文の数式カードに添える「文脈を見る」ボタン。押されるまで API を呼ばない
  // （ページ描画では文脈を取得しない）。
  function renderMaterialElementContextButton(elementType, elementId) {
    if (MATERIAL_ELEMENT_CONTEXT_TYPES.indexOf(elementType) < 0 || !elementId) return "";
    return '<button type="button" class="ls-material-context-btn"' +
      ' data-element-context-type="' + escHtml(elementType) + '"' +
      ' data-element-context-id="' + escHtml(elementId) + '"' +
      ' aria-label="この数式の文脈を見る">文脈を見る</button>';
  }

  // ── チップ ポップオーバー（Phase 1: トピック snapshot 内で完結）────────────
  // 既存の出典ポップアップ基盤（.src-popup / _positionSourcePopup / closeSourcePopup /
  // 外側クリック・Esc）を踏襲する。
  function evidenceChipPopoverHead(kind, title) {
    var kindLabel = materialEvidenceKindLabel(kind);
    var text = String(title == null ? "" : title).trim();
    return '<div class="src-popup-head">' +
      '<span class="src-popup-title">' + escHtml(text ? kindLabel + " ・ " + text : kindLabel) + '</span>' +
      '<button class="src-popup-close" aria-label="閉じる">×</button></div>';
  }

  function openEvidenceChipPopover(anchor, entry) {
    closeSourcePopup();
    var item = entry && entry.item;
    if (!item) return;
    var kind = item.kind === "component" ? "component" : "claim";
    // IK-0571（第 7 波）: 見出しも表示名を優先し、原文のままなら印を添える。
    var title = (item.display_label || item.title || item.label || item.id || "") +
      (item.title_original_mark || "");

    var pop = document.createElement("div");
    pop.className = "src-popup evidence-chip-popover";
    pop.id = "src-popup";
    // 文脈パネル（instance.component.label = 解析の英語名のことがある）が見出しを上書きしないよう、
    // ⚓ の表示名を控える（第 7 波・IK-0571）。
    if (item.display_label) pop.setAttribute("data-display-label", item.display_label);
    pop.innerHTML = evidenceChipPopoverHead(kind, title) +
      '<div class="src-popup-body evidence-chip-popover-body">' +
        (kind === "component" ? renderComponentChipPopoverBody(item, entry.resolver) : renderClaimChipPopoverBody(item)) +
      '</div>';
    document.body.appendChild(pop);
    _positionSourcePopup(pop, anchor);
    pop.querySelector(".src-popup-close").addEventListener("click", closeSourcePopup);
    document.addEventListener("mousedown", _srcOutsideClose, true);
    document.addEventListener("keydown", _srcEscClose, true);

    var moreBtn = pop.querySelector(".evidence-chip-popover-more-btn");
    if (moreBtn) {
      moreBtn.addEventListener("click", function () {
        openEvidenceChipContextPanel(pop, item, entry.resolver);
      });
    }

    // claim チップの「詳しく見る」（claim/equation 文脈 API）。component の
    // .evidence-chip-popover-more-btn（component 文脈 API）とは別ボタンで、
    // 呼ぶ API も別（混同しないようクラス名を分ける）。
    var ctxMoreBtn = pop.querySelector(".evidence-chip-popover-context-btn");
    if (ctxMoreBtn) {
      ctxMoreBtn.addEventListener("click", function () {
        openElementContextPanel(
          pop,
          ctxMoreBtn.getAttribute("data-element-context-type") || "",
          ctxMoreBtn.getAttribute("data-element-context-id") || ""
        );
      });
    }
  }

  function renderClaimChipPopoverBody(item) {
    var summary = (item && item.summary) || "この主張の詳細はまだ登録されていません。";
    return '<div class="evidence-chip-popover-claim">' + escHtml(summary) + '</div>' +
      elementContextMoreButton("claim", item && item.id);
  }

  // claim / equation 文脈パネルへの導線。押されるまで API を呼ばない。
  function elementContextMoreButton(elementType, elementId) {
    if (MATERIAL_ELEMENT_CONTEXT_TYPES.indexOf(elementType) < 0 || !elementId) return "";
    return '<div class="evidence-chip-popover-footer">' +
      '<button type="button" class="evidence-chip-popover-context-btn"' +
      ' data-element-context-type="' + escHtml(elementType) + '"' +
      ' data-element-context-id="' + escHtml(elementId) + '">詳しく見る</button>' +
    '</div>';
  }

  function renderComponentChipPopoverBody(item, resolver) {
    var position = (item && (item.narrative_role || item.teaching_takeaway || item.summary)) || "";
    var supports = item && item.supports;
    var html = "";
    if (position) html += '<div class="evidence-chip-popover-position">' + escHtml(position) + '</div>';
    if (!supports) {
      // rich フィールドが無い旧データ: summary のみ + 「詳しく見る」に留める（劣化許容）。
      if (!position) html += '<div class="evidence-chip-popover-position">この論文での位置づけはまだ登録されていません。</div>';
      html += evidenceChipPopoverMoreButton();
      return html;
    }
    html += renderSupportsSummaryLine(supports);
    html += renderSupportsTextSection("前提", supports.preconditions);
    html += renderSupportsTextSection("入力", supports.inputs);
    html += renderSupportsTextSection("出力", supports.outputs);
    html += renderSupportsTextSection("注意", supports.cautions);
    html += renderSupportsEquationSection(supports.equations, resolver);
    html += renderSupportsDependencySection(supports.dependencies);
    html += renderSupportsClaimSection(supports.claims, resolver);
    html += evidenceChipPopoverMoreButton();
    return html;
  }

  function evidenceChipPopoverMoreButton() {
    return '<div class="evidence-chip-popover-footer">' +
      '<button type="button" class="evidence-chip-popover-more-btn">詳しく見る</button>' +
    '</div>';
  }

  // 前提/入力/出力/注意/数式/主張のうち「中身のある欄だけ」の摘要行（例: 前提 · 数式）。
  // 第 25 周 第 10 波: 件数は出さない（学習者に数値を見せない規律。欄の名前で足りる）。
  function renderSupportsSummaryLine(supports) {
    var groups = [
      ["前提", supports.preconditions],
      ["入力", supports.inputs],
      ["出力", supports.outputs],
      ["注意", supports.cautions],
      ["数式", supports.equations],
      ["主張", supports.claims],
    ];
    var parts = [];
    groups.forEach(function (pair) {
      var list = pair[1];
      if (list && list.length) parts.push(pair[0]);
    });
    if (!parts.length) return "";
    return '<div class="evidence-chip-popover-summary-line">' + escHtml(parts.join(" · ")) + '</div>';
  }

  // preconditions/inputs/outputs/cautions は { text, claim_ids?, equation_ids? } の配列。
  // 裸のIDは出さず text のみを文リストにする（設計書 §5.4）。
  function renderSupportsTextSection(label, list) {
    // 第 25 周 第 8 波（IK-0571）: 原文の言語のままの項目にはサーバの原文の印（主張と同じ扱い）。
    var texts = (list || []).map(function (it) {
      return it && it.text ? it.text + (it.original_mark || "") : "";
    }).filter(Boolean);
    if (!texts.length) return "";
    return '<div class="evidence-chip-popover-section">' +
      '<div class="evidence-chip-popover-section-title">' + escHtml(label) + '</div>' +
      '<ul class="evidence-chip-popover-list">' +
      texts.map(function (t) { return '<li>' + escHtml(t) + '</li>'; }).join("") +
      '</ul></div>';
  }

  // supports.equations は Phase1 では { id, role } のみ（label 無し）なので、同じチャンクの
  // resolver で解決できたものだけ KaTeX 表示する（解決できない id はスキップ。設計書 §5.1）。
  function renderSupportsEquationSection(equations, resolver) {
    var items = (equations || []).map(function (eq) {
      if (!eq || !eq.id) return "";
      var resolved = resolver && resolver.resolveEquation ? resolver.resolveEquation(eq.id) : null;
      var latex = resolved ? (resolved.latex || resolved.summary || "") : "";
      if (!latex) return "";
      var roleLabel = MATERIAL_EVIDENCE_EQUATION_ROLE_LABELS[eq.role] || "";
      return '<div class="evidence-chip-popover-equation-item">' +
        (roleLabel ? '<span class="evidence-chip-popover-equation-role">' + escHtml(roleLabel) + '</span>' : "") +
        '<span class="evidence-chip-popover-equation-body">' + renderMaterialKatex(latex, true) + '</span>' +
      '</div>';
    }).filter(Boolean);
    if (!items.length) return "";
    return '<div class="evidence-chip-popover-section">' +
      '<div class="evidence-chip-popover-section-title">数式</div>' + items.join("") + '</div>';
  }

  function renderSupportsDependencySection(dependencies) {
    var texts = (dependencies || []).map(function (d) { return d && d.reason; }).filter(Boolean);
    if (!texts.length) return "";
    return '<div class="evidence-chip-popover-section">' +
      '<div class="evidence-chip-popover-section-title">関連</div>' +
      '<ul class="evidence-chip-popover-list">' +
      texts.map(function (t) { return '<li>' + escHtml(t) + '</li>'; }).join("") +
      '</ul></div>';
  }

  // supports.claims は claim_id の配列（Phase1）。同じチャンクの evidence registry
  // （kind=claim）で解決できたものだけ summary 文を表示する（裸のID一覧は出さない）。
  function renderSupportsClaimSection(claimIds, resolver) {
    var texts = [];
    (claimIds || []).forEach(function (cid) {
      var claimItem = resolver && resolver.resolveClaim ? resolver.resolveClaim(cid) : null;
      if (claimItem && claimItem.summary) texts.push(claimItem.summary);
    });
    if (!texts.length) return "";
    return '<div class="evidence-chip-popover-section">' +
      '<div class="evidence-chip-popover-section-title">主張</div>' +
      '<ul class="evidence-chip-popover-list">' +
      texts.map(function (t) { return '<li>' + escHtml(t) + '</li>'; }).join("") +
      '</ul></div>';
  }

  // ── 文脈パネル（Phase 2）+ グラフ（Phase 3）─────────────────────────────
  // 「詳しく見る」で GET /api/learning/courses/{courseId}/components/{componentId}/context
  // を取得し、ポップオーバー本体を「この論文では」「共通部品として」の2面に差し替える。
  function openEvidenceChipContextPanel(pop, item, resolver) {
    var body = pop.querySelector(".evidence-chip-popover-body");
    if (!body || !item) return;
    body.innerHTML = '<div class="evidence-chip-popover-loading">読み込み中…</div>';
    fetchComponentContextAndRender(pop, body, item.id, resolver);
  }

  // 焦点論文（docs/features/focus_document_design.md FD1/FD4）: 論文をまたいで衝突する
  // ID（comp_001 / eq_5）を「この論文」で先に解決させるため、表示中トピックと discuss 開幕で
  // 選んだ論文を参照として添える（サーバはスコープとの積でしか使わない）。
  function focusQuerySuffix(lead) {
    var parts = [];
    if (state.currentTopicId) parts.push("topic_id=" + encodeURIComponent(state.currentTopicId));
    var doc = (state.currentTopicId === DISCUSS_TOPIC_ID)
      ? state.discussFocusDocumentId
      : state.topicMaterialDocumentId;
    if (doc) parts.push("document_id=" + encodeURIComponent(doc));
    return parts.length ? (lead + parts.join("&")) : "";
  }

  async function fetchComponentContextAndRender(pop, body, componentId, resolver) {
    if (!componentId || !state.courseId) {
      body.textContent = "詳細情報を取得できませんでした。";
      return;
    }
    try {
      var res = await apiFetch("/learning/courses/" + state.courseId +
        "/components/" + encodeURIComponent(componentId) + "/context" + focusQuerySuffix("?"));
      if (!res.ok) { body.textContent = "詳細情報を取得できませんでした。"; return; }
      var data = await res.json();
      renderComponentContextPanel(pop, body, data, resolver);
      // 第 25 周 第 5 波（IK-0986）: 開いている部品の文脈（教員の説明を含む）を、ラッチが無い
      // 送信（音声ループ等）でも画面文脈の選択として申告できるよう控える（参照だけ = SA1）。
      // IK-1064: 部品の名前も控える（意図分類の画面の 1 行「教材の「…」を選んでいます」に使う。40 字・参照と名前だけ = SA1）。
      var openedComponent = (data && data.instance && data.instance.component) || {};
      state.openContextElement = {
        element_type: "component", element_id: String(componentId), pop: pop,
        element_label: String(openedComponent.label || (data && data.frozen_label) || "").slice(0, 40),
      };
    } catch (_) {
      body.textContent = "詳細情報を取得できませんでした。";
    }
  }

  // component_context の三層 DTO（instance / shared_part / graph）→ 統一パーツカードの
  // DTO。カードは `{focus, upper, lower}` の context_lens 形しか受けないため、
  //   instance.component + instance.in_paper → focus（本文は既存の優先順を維持）
  //   graph.upper / graph.lower           → 近傍 ITEM（旅の起点）
  // だけを写し、カードで表現できない三層固有の情報（supports の内訳・出典論文・
  // 教員の説明・shared_part の別名/標準化状況）はカード直後の詳細セクションと
  // 「共通部品として」タブに残す（情報を落とさない）。
  function componentContextToCardDto(data) {
    var instance = (data && data.instance) || {};
    var component = instance.component || {};
    var inPaper = instance.in_paper || {};
    var graph = (data && data.graph) || {};
    var graphFocus = graph.focus || {};
    return {
      focus: {
        element_type: "theory_component",
        element_id: (data && data.component_id) || graphFocus.id || "",
        // 第 25 周 第 7 波（IK-0571 の studio 側）: 原文の言語のままの名前・位置づけには
        // サーバの原文の印を添える（翻訳しない。日本語の候補はサーバが先に選んでいる）。
        label: (component.label || graphFocus.label || "") +
          (component.label ? (component.label_original_mark || "") : ""),
        // 「この論文での位置づけ」の優先順（narrative_role → teaching_takeaway →
        // summary）は既存表示と同一。
        intrinsic_summary: (inPaper.narrative_role || component.teaching_takeaway ||
          component.summary || "") + (inPaper.narrative_role ? (inPaper.narrative_role_original_mark || "") : ""),
      },
      upper: learnerElementCardItems(graph.upper),
      lower: learnerElementCardItems(graph.lower),
    };
  }

  // element-card.js が読み込めていない場合でも位置づけ本文だけは出す（fail-soft）。
  function componentContextCardOrFallbackHtml(cardDto, cardOpts) {
    var html = learnerElementCardHtml(cardDto, cardOpts);
    if (html) return html;
    var summary = (cardDto.focus && cardDto.focus.intrinsic_summary) || "";
    return '<div class="evidence-chip-popover-position">' +
      escHtml(summary || "この論文での位置づけはまだ登録されていません。") + '</div>';
  }

  // IK-0570: 中心命題・支持構造はこのポップオーバーからは開けない。サーバが添えた
  // 次の一歩の事実文（graph.exits、レーンごとに1回）をそのまま描く（文言を焼き込まない）。
  function componentContextExitsHtml(graph) {
    var exits = (graph && graph.exits) || {};
    var seen = {};
    var html = "";
    ["upper", "lower"].forEach(function (lane) {
      var fact = exits[lane];
      if (!fact || seen[fact]) return;
      seen[fact] = true;
      html += '<div class="evidence-chip-context-exit">' + escHtml(fact) + '</div>';
    });
    return html;
  }

  function renderComponentContextPanel(pop, body, data, resolver) {
    // 第 6 波（IK-1021）: 凍結時の部品が解析のやり直しで置き換わり、後継が決まらないときはサーバの事実文だけ。
    if (data && data.available === false) {
      // 第 7 波（IK-1021 doubt 側）: 見出しに凍結時の部品名、本文にサーバの事実文
      // （frozen_label_line — 「…再解析で置き換わり、後継が決まっていません。」）。
      var supersededTitle = pop.querySelector(".src-popup-title");
      if (supersededTitle && data.frozen_label) {
        supersededTitle.textContent = materialEvidenceKindLabel("component") + " ・ " + data.frozen_label;
      }
      body.innerHTML = '<div class="evidence-chip-context-exit" data-component-superseded>' +
        escHtml(data.frozen_label_line || data.note || "詳細情報を取得できませんでした。") + '</div>';
      return;
    }
    var instance = (data && data.instance) || {};
    var sharedPart = data && data.shared_part;
    var graph = data && data.graph;

    var headTitle = pop.querySelector(".src-popup-title");
    // 第 25 周 第 7 波（IK-0571 の studio 側）: ⚓ の表示名（日本語の見出し）があればそれを保ち、
    // 無ければ部品名にサーバの原文の印を添える（翻訳はしない）。
    var displayLabel = pop.getAttribute ? (pop.getAttribute("data-display-label") || "") : "";
    if (headTitle && displayLabel) {
      headTitle.textContent = materialEvidenceKindLabel("component") + " ・ " + displayLabel;
    } else if (headTitle && instance.component && instance.component.label) {
      headTitle.textContent = materialEvidenceKindLabel("component") + " ・ " + instance.component.label +
        (instance.component.label_original_mark || "");
    }

    var cardDto = componentContextToCardDto(data);
    var cardOpts = learnerElementCardOpts(function (item) {
      travelToElementContext(pop, body, item);
    });

    var html = '<div class="evidence-chip-context-tabs" role="tablist">' +
      '<button type="button" class="evidence-chip-context-tab active" data-tab="instance">この論文では</button>' +
      (sharedPart ? '<button type="button" class="evidence-chip-context-tab" data-tab="shared">共通部品として</button>' : "") +
    '</div>' +
    '<div class="evidence-chip-context-pane" data-pane="instance">' +
      // 第 6 波（IK-1021）: 置き換わった部品を出典の重なりで新しい部品へつないだ事実（サーバの文）。
      (data && data.version_note
        ? '<div class="evidence-chip-context-exit" data-component-remapped>' + escHtml(data.version_note) + '</div>'
        : "") +
      componentContextCardOrFallbackHtml(cardDto, cardOpts) +
      componentContextExitsHtml(graph) +
      renderContextInstanceDetails(instance, resolver) +
      // IK-0863: 「共通部品として」が無いときはサーバの事実文を末尾に描く（理由を黙らない）。
      (!sharedPart && data && data.shared_part_note
        ? '<div class="evidence-chip-context-exit" data-shared-part-note>' + escHtml(data.shared_part_note) + '</div>'
        : "") +
    '</div>' +
    (sharedPart ? '<div class="evidence-chip-context-pane" data-pane="shared" hidden>' + renderContextSharedPane(sharedPart) + '</div>' : "") +
    (graph ? '<div class="evidence-chip-context-graph-toggle">' +
        '<button type="button" class="evidence-chip-context-graph-btn">グラフで見る</button>' +
      '</div><div class="evidence-chip-context-graph" hidden></div>' : "");

    body.innerHTML = html;
    bindLearnerElementCard(body.querySelector('[data-pane="instance"]'), cardDto, cardOpts);

    var tabs = body.querySelectorAll(".evidence-chip-context-tab");
    tabs.forEach(function (tabBtn) {
      tabBtn.addEventListener("click", function () {
        tabs.forEach(function (t) { t.classList.remove("active"); });
        tabBtn.classList.add("active");
        body.querySelectorAll(".evidence-chip-context-pane").forEach(function (pane) {
          pane.hidden = pane.getAttribute("data-pane") !== tabBtn.getAttribute("data-tab");
        });
      });
    });

    if (graph) {
      var graphBtn = body.querySelector(".evidence-chip-context-graph-btn");
      var graphContainer = body.querySelector(".evidence-chip-context-graph");
      if (graphBtn && graphContainer) {
        graphBtn.addEventListener("click", function () {
          graphContainer.hidden = !graphContainer.hidden;
          if (!graphContainer.hidden && !graphContainer._rendered) {
            graphContainer.appendChild(buildEvidenceContextGraphSvg(graph, function (node) {
              navigateEvidenceContextGraph(pop, body, node);
            }));
            graphContainer._rendered = true;
          }
        });
      }
    }

    // 構造の降下路（Phase 3）: マウント後に「降下路」枠を差し込む
    // （renderElementContextPanel 側と同じパターン）。
    var descentComponentId = (data && data.component_id) ||
      ((graph && graph.focus && graph.focus.id) || "");
    insertDescentFrame(pop, body, "component", descentComponentId);
  }

  // 「グラフで見る」内のノードクリック（旅）。theory_component かつ navigable な
  // ノードのみ辿れる。パンくずは持たず、パネルをその場で置き換える。
  function navigateEvidenceContextGraph(pop, body, node) {
    if (!node || node.element_type !== "theory_component" || !node.navigable || !node.id) return;
    body.innerHTML = '<div class="evidence-chip-popover-loading">読み込み中…</div>';
    fetchComponentContextAndRender(pop, body, node.id, null);
  }

  // 統一パーツカードで表現できない component 固有の内訳（supports / 出典論文 /
  // 教員の説明）。「この論文での位置づけ」本文と近傍レーンはカード側が描くため、
  // ここでは繰り返さない。
  function renderContextInstanceDetails(instance, resolver) {
    var inPaper = instance.in_paper || {};
    var supports = instance.supports || {};
    var html = "";
    if (inPaper.graph_summary_excerpt) {
      html += '<div class="evidence-chip-context-graph-summary">' + escHtml(inPaper.graph_summary_excerpt) + '</div>';
    }
    html += renderSupportsSummaryLine(supports);
    html += renderSupportsTextSection("前提", supports.preconditions);
    html += renderSupportsTextSection("入力", supports.inputs);
    html += renderSupportsTextSection("出力", supports.outputs);
    html += renderSupportsTextSection("注意", supports.cautions);
    html += renderContextEquationSection(supports.equations, resolver);
    html += renderContextDependencySection(supports.dependencies);
    html += renderContextClaimSection(supports.claims);
    if (inPaper.document && inPaper.document.title) {
      html += '<div class="evidence-chip-context-document">出典論文: ' + escHtml(inPaper.document.title) + '</div>';
    }
    if (instance.explanation && (instance.explanation.body || instance.explanation.title)) {
      html += '<div class="evidence-chip-context-explanation">' +
        '<div class="evidence-chip-popover-section-title">教員の説明</div>' +
        (instance.explanation.title ? '<div class="evidence-chip-context-explanation-title">' + escHtml(instance.explanation.title) + '</div>' : "") +
        (instance.explanation.body ? '<div>' + escHtml(instance.explanation.body) + '</div>' : "") +
        (instance.explanation.endorsement_label ? '<div class="evidence-chip-context-explanation-endorsement">' + escHtml(instance.explanation.endorsement_label) + '</div>' : "") +
      '</div>';
    }
    // 内訳が無い場合は空を返す（「位置づけが未登録」の事実文はカード本文側の縮退
    // 表示が担う。同じ趣旨の文を二重に出さない）。
    return html;
  }

  // Phase2 API は equations に label を持つため、latex が解決できなくても label + role は
  // 常に表示する（Phase1のポップオーバーと違いスキップしない。設計書 §5.4）。
  function renderContextEquationSection(equations, resolver) {
    var items = (equations || []).map(function (eq) {
      if (!eq) return "";
      var roleLabel = MATERIAL_EVIDENCE_EQUATION_ROLE_LABELS[eq.role] || "";
      var resolved = resolver && resolver.resolveEquation ? resolver.resolveEquation(eq.id) : null;
      var latex = resolved ? (resolved.latex || resolved.summary || "") : "";
      return '<div class="evidence-chip-popover-equation-item">' +
        (roleLabel ? '<span class="evidence-chip-popover-equation-role">' + escHtml(roleLabel) + '</span>' : "") +
        '<span class="evidence-chip-popover-equation-body">' +
        // IK-0894: 教材の式に解決できない式は、サーバが同梱した式本文（latex）を数式で描く。
        // 無ければ表示名を描く（表示名の $…$ は数式区間 — equation_display_label の契約）。
        (latex ? renderMaterialKatex(latex, true)
          : (eq.latex ? renderMaterialKatex(eq.latex, true)
            : renderTextWithInlineMath(eq.label || ""))) +
        '</span>' +
        // 復元由来の式の事実文（サーバの label_note を素通し。JS に文言を持たない）。
        (eq.label_note ? '<span class="evidence-chip-popover-equation-note">' + escHtml(eq.label_note) + '</span>' : "") +
        '</div>';
    }).join("");
    if (!items) return "";
    return '<div class="evidence-chip-popover-section">' +
      '<div class="evidence-chip-popover-section-title">数式</div>' + items + '</div>';
  }

  function renderContextDependencySection(dependencies) {
    var texts = (dependencies || []).map(function (d) {
      if (!d) return "";
      var t = d.reason || "";
      if (d.target_label) t = t ? (d.target_label + " — " + t) : d.target_label;
      return t ? t + (d.original_mark || "") : t;
    }).filter(Boolean);
    if (!texts.length) return "";
    return '<div class="evidence-chip-popover-section">' +
      '<div class="evidence-chip-popover-section-title">関連</div>' +
      '<ul class="evidence-chip-popover-list">' +
      texts.map(function (t) { return '<li>' + escHtml(t) + '</li>'; }).join("") +
      '</ul></div>';
  }

  function renderContextClaimSection(claims) {
    // 第 25 周 第 7 波（IK-0571 の studio 側）: 原文の言語のままの主張にはサーバの原文の印。
    var texts = (claims || []).map(function (c) {
      return c && c.excerpt ? c.excerpt + (c.original_mark || "") : "";
    }).filter(Boolean);
    if (!texts.length) return "";
    return '<div class="evidence-chip-popover-section">' +
      '<div class="evidence-chip-popover-section-title">主張</div>' +
      '<ul class="evidence-chip-popover-list">' +
      texts.map(function (t) { return '<li>' + escHtml(t) + '</li>'; }).join("") +
      '</ul></div>';
  }

  function renderContextSharedPane(sharedPart) {
    var entry = sharedPart.entry || {};
    var html = "";
    // IK-0917: 見出しはサーバの固定文（同一性リンクの意味 = 教員が同じものとして確かめた）を素通し。
    if (sharedPart.heading) html += '<div class="evidence-chip-popover-section-title" data-shared-part-heading>' + escHtml(sharedPart.heading) + '</div>';
    if (entry.name) html += '<div class="evidence-chip-context-shared-name">' + escHtml(entry.name) + '</div>';
    if (entry.aliases && entry.aliases.length) {
      html += '<div class="evidence-chip-context-shared-aliases">別名: ' + escHtml(entry.aliases.join(" ・ ")) + '</div>';
    }
    if (entry.summary) html += '<div class="evidence-chip-popover-position">' + escHtml(entry.summary) + '</div>';
    // IK-0959: 標準化の評価は教員が確定した値だけを、サーバが学生向けの 1 文にして返す
    // （未評価はキー自体が無い）。生の enum を語表で引いて描かない。
    if (entry.standardization_note) {
      html += '<div class="evidence-chip-context-shared-status" data-shared-part-standardization>' + escHtml(entry.standardization_note) + '</div>';
    }
    // IK-0920: 他の論文は確定リンクから導いた題名で列挙する（件数は出さない）。前置き・空の事実文はサーバ固定文。
    var otherDocs = (entry.other_documents || []).map(function (d) { return d && d.title; }).filter(Boolean);
    if (otherDocs.length) {
      html += '<div class="evidence-chip-context-shared-documents" data-shared-part-documents>' +
        (entry.other_documents_lead ? '<div class="evidence-chip-popover-position">' + escHtml(entry.other_documents_lead) + '</div>' : "") +
        '<ul class="evidence-chip-popover-list">' +
        otherDocs.map(function (t) { return '<li>' + escHtml(t) + '</li>'; }).join("") +
        (entry.other_documents_truncated ? '<li>ほか</li>' : "") +
        '</ul></div>';
    } else if (entry.other_documents_note) {
      html += '<div class="evidence-chip-context-exit" data-shared-part-documents-note>' + escHtml(entry.other_documents_note) + '</div>';
    }
    return html || '<div class="evidence-chip-popover-position">共通部品としての情報はまだ登録されていません。</div>';
  }

  // ── claim / equation の上位・下位文脈パネル（learner element context, Phase 3）───
  // claim チップの「詳しく見る」・数式カードの「文脈を見る」から開く。要素そのものの
  // 内訳ではなく「この論文でどこにつながっているか」を事実文で並べる。教員向けの
  // deliberation 導線・notes（運用語彙）・confidence 等の数値は出さない。

  // 既存ポップオーバーの本体を文脈パネルに差し替える（claim チップ経路）。
  function openElementContextPanel(pop, elementType, elementId) {
    var body = pop && pop.querySelector(".evidence-chip-popover-body");
    if (!body) return;
    body.innerHTML = '<div class="evidence-chip-popover-loading">読み込み中…</div>';
    fetchElementContextAndRender(pop, body, elementType, elementId);
  }

  // 数式カード等、チップ以外のアンカーから新しくポップオーバーを開く（equation 経路）。
  function openElementContextPopover(anchor, elementType, elementId) {
    if (!anchor || MATERIAL_ELEMENT_CONTEXT_TYPES.indexOf(elementType) < 0 || !elementId) return;
    // 出典ポップアップ内の教材本文から押された場合、closeSourcePopup で anchor 自身が
    // DOM から外れて矩形が取れなくなる。閉じる前に矩形を控えて位置決めに使う。
    var anchorRect = anchor.getBoundingClientRect();
    var anchorLike = { getBoundingClientRect: function () { return anchorRect; } };
    closeSourcePopup();
    var kind = elementType === "claim" ? "claim" : "equation";
    var pop = document.createElement("div");
    pop.className = "src-popup evidence-chip-popover";
    pop.id = "src-popup";
    // 読み込み中は種別ラベルだけにする（内部 ID（eq_tex_b14 等）を見出しに出さない。
    // 読める見出しは取得後に renderElementContextPanel が差し替える）。
    pop.innerHTML = evidenceChipPopoverHead(kind, "") +
      '<div class="src-popup-body evidence-chip-popover-body">' +
        '<div class="evidence-chip-popover-loading">読み込み中…</div>' +
      '</div>';
    document.body.appendChild(pop);
    _positionSourcePopup(pop, anchorLike);
    pop.querySelector(".src-popup-close").addEventListener("click", closeSourcePopup);
    document.addEventListener("mousedown", _srcOutsideClose, true);
    document.addEventListener("keydown", _srcEscClose, true);
    fetchElementContextAndRender(pop, pop.querySelector(".evidence-chip-popover-body"), elementType, elementId);
  }

  // 許可された element_type（claim / equation）だけ API パスを組む（fail-closed）。
  function elementContextApiPath(elementType, elementId) {
    var seg = MATERIAL_ELEMENT_CONTEXT_PATHS[elementType];
    if (!seg || !elementId || !state.courseId) return "";
    // 第 15 周: 式 ID は印字番号由来で論文をまたいで衝突する（eq_5）— 表示中トピックの
    // 論文で先に解決させる（別論文の「式 (5)」の文脈を出さない）。
    var q = state.currentTopicId ? "?topic_id=" + encodeURIComponent(state.currentTopicId) : "";
    return "/learning/courses/" + state.courseId + seg + encodeURIComponent(elementId) + "/context" + q;
  }

  async function fetchElementContextAndRender(pop, body, elementType, elementId) {
    if (!body) return;
    var path = elementContextApiPath(elementType, elementId);
    if (!path) { body.textContent = MATERIAL_ELEMENT_CONTEXT_UNAVAILABLE; return; }
    var cacheKey = elementType + ":" + elementId + ":" + (state.currentTopicId || "");
    if (Object.prototype.hasOwnProperty.call(materialElementContextCache, cacheKey)) {
      renderElementContextPanel(pop, body, elementType, materialElementContextCache[cacheKey]);
      return;
    }
    try {
      var res = await apiFetch(path);
      // 404（未受講・コース外・解決不能）も含め、失敗は同じ事実文に縮退する。
      if (!res.ok) { body.textContent = MATERIAL_ELEMENT_CONTEXT_UNAVAILABLE; return; }
      var data = await res.json();
      materialElementContextCache[cacheKey] = data;
      renderElementContextPanel(pop, body, elementType, data);
    } catch (_) {
      body.textContent = MATERIAL_ELEMENT_CONTEXT_UNAVAILABLE;
    }
  }

  // element_context の DTO（{focus, upper, lower, notes}）→ 統一パーツカードの DTO。
  // サーバ側（core/element_context.py）で candidate 除去・confidence 除去・内部ID遮断は
  // 済んでいるため、ここは形の写し替えだけで足りる。notes は渡さない（学習者に教員向け
  // 運用語彙を出さない既存不変条項）。
  function elementContextToCardDto(elementType, data) {
    var focus = (data && data.focus) || {};
    var cardFocus = {
      element_type: LEARNER_CARD_FOCUS_TYPES[elementType] || elementType,
      element_id: focus.element_id,
      label: focus.label,
      // DTO v2: ラベルラダーの結果（headline）と「これは何か / 位置づけ」の
      // 構造化ブロック。旧サーバは持たないのでキーが無ければ渡さない。
      headline: focus.headline,
      intrinsic_summary: focus.intrinsic_summary,
    };
    if (focus.intrinsic) cardFocus.intrinsic = focus.intrinsic;
    if (focus.placement) cardFocus.placement = focus.placement;
    if (focus.contextual_role_source) {
      cardFocus.contextual_role_source = focus.contextual_role_source;
    }
    // 数式は式そのものを再掲しない（EC1）。本文は「役割 / 意味の要約 / 記号の意味」に
    // 差し替える（ホバーと同じ材料・同じ順序 = EC5）。サーバ側（core/element_context.py）
    // が TeX を落として役割・記号を載せてくるので、ここは組み立てるだけ。
    // DTO v2 の intrinsic が来ているときはカードが同じ材料を構造化して描くため、
    // 平文の連結（旧サーバ互換パス）は行わない。
    if (elementType === "equation" && !focus.intrinsic) {
      var eqLines = equationExplanatoryLines(focus, cardFocus.label);
      cardFocus.intrinsic_summary = eqLines.join("\n");
    }
    // 旧サーバ / 旧スナップショット防御: label と intrinsic_summary が同一値のときは
    // 見出しを種別チップだけにする（同じ文字列を二度出さない）。
    if (cardFocus.label && cardFocus.label === cardFocus.intrinsic_summary) {
      cardFocus.label = "";
    }
    // contextual_role は表示してよいときだけ両方のキーが来る（AI 候補・未同定は
    // サーバ側でキーごと落ちてくる）ので、存在すればそのまま渡す。
    if (focus.contextual_role) {
      cardFocus.contextual_role = focus.contextual_role;
      cardFocus.contextual_role_status = focus.contextual_role_status;
    }
    if (focus.generic) cardFocus.generic = focus.generic;
    // 導出ストーリー（equation focus のみ）。トップレベル / focus 配下の
    // どちらで来ても受ける（サーバ実装の置き場所に依存しない）。
    var derivations = (focus.derivations || (data && data.derivations)) || [];
    return {
      focus: cardFocus,
      upper: learnerElementCardItems(data && data.upper),
      lower: learnerElementCardItems(data && data.lower),
      derivations: derivations,
    };
  }

  function renderElementContextPanel(pop, body, elementType, data) {
    if (!data || data.available !== true) {
      // available:false の note はサーバ側の事実文。無ければ既定の事実文に縮退。
      var note = data && typeof data.note === "string" ? data.note.trim() : "";
      body.textContent = note || MATERIAL_ELEMENT_CONTEXT_UNAVAILABLE;
      return;
    }
    var focus = data.focus || {};

    // タイトルは種別ラベル（+ 読める見出しがあるときだけ ・ で連結）。数式は
    // サーバ側で TeX を落として式番号 or 空になっているため、生 TeX が出ることは無い
    // （EC1）。空のときは「数式 ・ 」の宙ぶらりんを作らない。
    var headTitle = pop && pop.querySelector(".src-popup-title");
    if (headTitle) {
      var kindLabel = materialEvidenceKindLabel(elementType);
      // DTO v2 はラベルラダーの結果を headline に載せる（label と同値の契約だが、
      // 旧サーバは headline を持たないので label へフォールバックする）。
      var focusLabel = typeof focus.headline === "string" ? focus.headline.trim() : "";
      if (!focusLabel) focusLabel = typeof focus.label === "string" ? focus.label.trim() : "";
      headTitle.textContent = focusLabel ? kindLabel + " ・ " + focusLabel : kindLabel;
    }

    var dto = elementContextToCardDto(elementType, data);
    var opts = learnerElementCardOpts(function (item) {
      travelToElementContext(pop, body, item);
    });
    var html = learnerElementCardHtml(dto, opts);
    if (!html) {
      body.textContent = MATERIAL_ELEMENT_CONTEXT_UNAVAILABLE;
      return;
    }
    body.innerHTML = html;
    bindLearnerElementCard(body, dto, opts);
    // 構造の降下路（Phase 3）: マウント後に「降下路」枠を差し込む
    // （augmentLearnerElementCardJumps と同じ「mount 後に行を差し込む」パターン。
    // element-card.js の actionsHtml（readonly で非描画）は使わない）。
    insertDescentFrame(pop, body, elementType, focus.element_id || "");
  }

  // ══════════════════════════════════════════════════════════════════
  // 構造の降下路（Phase 3 — 足場ダイヤル・楽屋 v1,
  // docs/features/structure_descent_design.md §3/§4）。
  //
  //  - SD1: 段を引くのは常に本人。開示状況はクライアント側のみで持ち、サーバへ
  //    送らない・記録しない（自動開放・誘導をしない）。
  //  - SD3: 産出欄（自分の語で書く欄）は無判定 — どこにも送信・保存しない。
  //  - SD4: 楽屋での質問・閲覧は集計に入らない（learning_chat へ backstage: true）。
  //  - SD6: 宣言された留保 — 宣言一行を枠の先頭に常設する。
  //  - 段・step の本文はすべて createElement + textContent で描画する
  //    （本文変数を innerHTML に渡さない）。新ボタンに data-evidence-ref は付けない
  //    （ホバー係留 _latchState との干渉回避）。
  // ══════════════════════════════════════════════════════════════════
  const DESCENT_DECLARATION = "いまは答えを配らない対話です";
  const BACKSTAGE_DECLARATION = "ここでの質問と閲覧は集計に入りません。記録はあなたにだけ残ります";
  const BACKSTAGE_STEP_TITLES = {
    notation_patterns: "この分野の記法の約束",
    symbol_definitions: "記号の定義",
    generic_explanations: "前提概念の一般説明",
  };

  // 産出欄（SD3: 無判定）。書かれた内容はどこにも送信・保存しない — この関数が返す
  // 静的 HTML に入力を読み取る配線・送信ボタンは一切付けない（ガードレールが構造検査）。
  function buildDescentProduceAreaHtml() {
    return '<details class="descent-produce">' +
      '<summary>自分の語で書いてみる（任意・判定されません）</summary>' +
      '<textarea class="descent-produce-input" rows="3" ' +
        'placeholder="ここに書いた内容は保存されません"></textarea>' +
    '</details>';
  }

  // 要素文脈パネルのマウント直後に呼ばれ、「降下路」枠を body 末尾へ差し込む。
  // elementType は ladder API の語彙（equation / component / claim）。
  function insertDescentFrame(pop, body, elementType, elementId) {
    if (!pop || !body || !elementType || !elementId || !state.courseId) return;
    const holder = document.createElement("div");
    // シェルは静的文字列のみ（変数を混ぜない）。data-ui-anchor はインスペクト・モード
    // （？使い方）と網羅テストが拾う literal 形でルート要素に付ける。
    holder.innerHTML =
      '<div class="descent-frame" data-ui-anchor="material.descent-ladder">' +
        '<div class="descent-declaration"></div>' +
        '<div class="descent-rungs"></div>' +
        '<div class="descent-actions">' +
          '<button type="button" class="descent-hint-btn">ヒントを一段引く</button>' +
          '<button type="button" class="descent-backstage-btn">楽屋へ降りる</button>' +
        '</div>' +
        buildDescentProduceAreaHtml() +
      '</div>';
    const frame = holder.firstElementChild;
    frame.querySelector(".descent-declaration").textContent = DESCENT_DECLARATION;

    const hintBtn = frame.querySelector(".descent-hint-btn");
    const rungsBox = frame.querySelector(".descent-rungs");
    // 梯子は初回クリックで1回だけ取得し、開示順の制御はクライアント側のみで持つ
    // （SD1: サーバへ開示状況を送らない・記録しない）。
    let ladder = null;
    let opened = 0;
    let loading = false;
    hintBtn.addEventListener("click", async () => {
      if (loading) return;
      if (!ladder) {
        loading = true;
        try {
          const res = await apiFetch("/learning/courses/" + state.courseId +
            "/descent/ladder?element_type=" + encodeURIComponent(elementType) +
            "&element_id=" + encodeURIComponent(elementId) + focusQuerySuffix("&"));
          if (!res.ok) { frame.remove(); return; }
          const data = await res.json();
          if (!data || data.available !== true ||
              !Array.isArray(data.rungs) || !data.rungs.length) {
            // 第 17 周 D3: 組めなかった理由と次の一手（サーバの事実文）があれば素通しで出す。
            const facts = (data && Array.isArray(data.facts)) ? data.facts.filter(Boolean) : [];
            if (facts.length) {
              facts.forEach((f) => {
                const line = document.createElement("div");
                line.className = "descent-unavailable-fact";
                line.textContent = String(f);
                rungsBox.appendChild(line);
              });
              hintBtn.disabled = true;
              return;
            }
            // 理由も無ければ枠ごと静かに消す（エラー文を出さない）。
            frame.remove();
            return;
          }
          ladder = data;
          if (data.target_label) {
            // どの要素の段かを先頭に示す（サーバが解決した表示ラベルの素通し）。
            const target = document.createElement("div");
            target.className = "descent-target";
            target.textContent = "対象: " + data.target_label;
            rungsBox.parentNode.insertBefore(target, rungsBox);
          }
        } catch (_) {
          frame.remove();
          return;
        } finally {
          loading = false;
        }
      }
      if (opened < ladder.rungs.length) {
        rungsBox.appendChild(buildDescentRungNode(ladder.rungs[opened]));
        opened += 1;
      }
      if (opened >= ladder.rungs.length) {
        hintBtn.disabled = true;
        hintBtn.textContent = "すべて開きました";
      }
    });

    frame.querySelector(".descent-backstage-btn").addEventListener("click", () => {
      openBackstagePanel(pop, body, elementType, elementId);
    });

    body.appendChild(frame);
  }

  // 段の描画（すべて createElement + textContent。symbols は表ではなく行リスト）。
  function buildDescentRungNode(rung) {
    const node = document.createElement("div");
    node.className = "descent-rung";
    if (!rung || typeof rung !== "object") return node;
    const addLine = (parent, cls, text) => {
      if (!text) return;
      const line = document.createElement("div");
      line.className = cls;
      line.textContent = String(text);
      parent.appendChild(line);
    };
    if (rung.kind === "stage_fact") {
      addLine(node, "descent-rung-stage-label", rung.stage_label);
      addLine(node, "descent-rung-text", rung.text);
    } else if (rung.kind === "symbols") {
      (rung.items || []).forEach((item) => {
        if (!item) return;
        const row = document.createElement("div");
        row.className = "descent-symbol-row";
        addLine(row, "descent-symbol-head",
          [item.symbol, item.definition_status_label].filter(Boolean).join(" — "));
        addLine(row, "descent-symbol-line", item.meaning);
        const scopeBits = [];
        if (item.scope_label) scopeBits.push(item.scope_label);
        const variants = Array.isArray(item.variants) ? item.variants.filter(Boolean) : [];
        if (variants.length) scopeBits.push("表記ゆれ: " + variants.join("、"));
        addLine(row, "descent-symbol-line", scopeBits.join(" ／ "));
        // 定義が無い記号の事実文（「論文中に明示的な定義が見つかりません」等）を
        // そのまま出す（正直に・言い換えない）。
        addLine(row, "descent-symbol-line", item.missing_fact);
        node.appendChild(row);
      });
    } else if (rung.kind === "reveal") {
      (rung.items || []).forEach((item) => {
        if (!item) return;
        const row = document.createElement("div");
        row.className = "descent-reveal-row";
        // 手法のカード Phase 4（method_cards_design.md §8.2）: 参照（method_card）があるときだけ、
        // 操作のラベルを押すとカードが開く（自動で開かない = MC8）。無ければ従来どおりの 1 行（MC11）。
        const mcRef = item.method_card;
        if (mcRef && mcRef.card_key && item.operation_label && window.MethodCard &&
            typeof window.MethodCard.open === "function") {
          const opBtn = document.createElement("button");
          opBtn.type = "button";
          opBtn.className = "descent-reveal-op mc-descent-open";
          opBtn.setAttribute("data-ui-anchor", "material.method-card");
          opBtn.title = "手法のカードを開く";
          opBtn.textContent = String(item.operation_label);
          opBtn.addEventListener("click", () => {
            // 「この論文での使われ方」: 参照に番地（document_id / step_ref）があるときだけ渡す。
            const mcCtx = { mode: "learner", course_id: String(state.courseId || "") };
            if (mcRef.document_id && mcRef.step_ref) {
              mcCtx.document_id = String(mcRef.document_id);
              mcCtx.step = String(mcRef.step_ref);
            }
            window.MethodCard.open(
              { card_key: mcRef.card_key, level: mcRef.level, name: mcRef.name, mark: mcRef.mark },
              mcCtx
            );
          });
          row.appendChild(opBtn);
        } else {
          addLine(row, "descent-reveal-op", item.operation_label);
        }
        addLine(row, "descent-rung-text", item.reason);
        const inputs = Array.isArray(item.input_labels) ? item.input_labels.filter(Boolean) : [];
        const outputs = Array.isArray(item.output_labels) ? item.output_labels.filter(Boolean) : [];
        if (inputs.length) addLine(row, "descent-reveal-io", "入力: " + inputs.join("、"));
        if (outputs.length) addLine(row, "descent-reveal-io", "出力: " + outputs.join("、"));
        node.appendChild(row);
      });
      addLine(node, "descent-rung-note", rung.note);
      addLine(node, "descent-rung-note", rung.reason);
    } else {
      // recall_prompt（1段目の想起プロンプト）と未知 kind は text をそのまま出す。
      addLine(node, "descent-rung-text", rung.text);
    }
    return node;
  }

  // 楽屋（§4, SD4）。ポップオーバー本体を楽屋パネルへ置き換える。「本流に戻る」は
  // 直前の DOM をそのまま復元する（再フェッチしない — 開いた段・入力中の産出欄も残る）。
  async function openBackstagePanel(pop, body, elementType, elementId) {
    if (!pop || !body || !state.courseId) return;
    const stash = document.createDocumentFragment();
    while (body.firstChild) stash.appendChild(body.firstChild);

    const panel = document.createElement("div");
    panel.className = "backstage-panel";
    // シェルは静的文字列のみ（変数を混ぜない）。
    panel.innerHTML =
      '<div class="backstage-declaration"></div>' +
      '<div class="backstage-steps"></div>' +
      '<div class="backstage-ask">' +
        '<textarea class="backstage-ask-input" rows="2" ' +
          'placeholder="気になっていることをここで質問できます"></textarea>' +
        '<button type="button" class="backstage-ask-btn">楽屋で質問する</button>' +
        '<div class="backstage-ask-note" hidden></div>' +
      '</div>' +
      '<button type="button" class="backstage-return-btn">本流に戻る</button>';

    const decl = panel.querySelector(".backstage-declaration");
    // フェッチ前はローカル定数で同文を先出しし、取得後に API の宣言文へ差し替える。
    decl.textContent = BACKSTAGE_DECLARATION;

    const askInput = panel.querySelector(".backstage-ask-input");
    const askNote = panel.querySelector(".backstage-ask-note");
    panel.querySelector(".backstage-ask-btn").addEventListener("click", () => {
      const text = askInput.value.trim();
      if (!text || typeof window.sendPrompt !== "function") return;
      // 楽屋フラグ付きで既存チャットへ送る（痕跡が楽屋扱いになる。SD4）。
      window.sendPrompt(text, { backstage: true });
      askInput.value = "";
      askNote.textContent = "回答は会話欄に表示されます。この質問は集計に入りません";
      askNote.hidden = false;
    });

    panel.querySelector(".backstage-return-btn").addEventListener("click", () => {
      panel.remove();
      body.appendChild(stash);
    });

    body.appendChild(panel);

    try {
      const res = await apiFetch("/learning/courses/" + state.courseId +
        "/descent/backstage-path?element_type=" + encodeURIComponent(elementType) +
        "&element_id=" + encodeURIComponent(elementId) + focusQuerySuffix("&"));
      if (!res.ok) return; // 失敗しても楽屋は開いたまま（宣言・質問欄・戻るは生きる）
      const data = await res.json();
      if (data && typeof data.declaration === "string" && data.declaration) {
        decl.textContent = data.declaration;
      }
      renderBackstageSteps(panel.querySelector(".backstage-steps"), data && data.steps);
    } catch (_) { /* fail-soft: 楽屋の骨格（宣言・質問欄・戻る）は維持する */ }
  }

  // 楽屋の step 描画（見出しは固定語彙・本文は textContent のみ）。
  function renderBackstageSteps(box, steps) {
    if (!box || !Array.isArray(steps)) return;
    steps.forEach((step) => {
      if (!step || !step.kind) return;
      const sec = document.createElement("div");
      sec.className = "backstage-step";
      const heading = BACKSTAGE_STEP_TITLES[step.kind] || "";
      if (heading) {
        const title = document.createElement("div");
        title.className = "backstage-step-title";
        title.textContent = heading;
        sec.appendChild(title);
      }
      (step.items || []).forEach((item) => {
        const text = backstageItemText(item);
        if (!text) return;
        const row = document.createElement("div");
        row.className = "backstage-step-item";
        row.textContent = text;
        sec.appendChild(row);
      });
      if (sec.childNodes.length) box.appendChild(sec);
    });
  }

  // step item → 1行テキスト（形はサーバ側の裁量に依存するため防御的に読む。
  // generic_explanations は {body}、それ以外は主要フィールドの連結）。
  function backstageItemText(item) {
    if (item == null) return "";
    if (typeof item === "string") return item;
    if (typeof item !== "object") return String(item);
    if (typeof item.body === "string" && item.body) return item.body;
    const bits = [];
    ["symbol", "pattern", "label", "text", "meaning", "definition",
      "description", "scope_label", "missing_fact"].forEach((key) => {
      if (typeof item[key] === "string" && item[key]) bits.push(item[key]);
    });
    return bits.join(" — ");
  }

  // ITEM が現在トピックの教材本文に担体（[data-evidence-ref]）を持つかを調べ、持つ
  // ときだけ ref を返す。claim の id は DB UUID のことがあり教材側 ref（agent 側 ID）と
  // 一致しない場合がある — 一致しなければジャンプボタンを出さない（表示のみ）。
  function materialElementContextJumpRef(item) {
    if (!item || !item.id) return "";
    var kind = MATERIAL_ELEMENT_CONTEXT_REF_KINDS[item.element_type];
    if (!kind) return "";
    var ref = kind + ":" + normalizeMaterialEvidenceId(item.id);
    if (!/^[a-z_]+:[A-Za-z0-9_.\-]+$/.test(ref)) return "";
    return document.querySelector('[data-evidence-ref="' + ref + '"]') ? ref : "";
  }

  // 教材内ジャンプ: ポップオーバーを閉じて該当担体までスクロールし、一時的に光らせる。
  function jumpToMaterialEvidenceRef(ref) {
    if (!ref || !/^[a-z_]+:[A-Za-z0-9_.\-]+$/.test(ref)) return;
    var el = document.querySelector('[data-evidence-ref="' + ref + '"]');
    if (!el) return;
    closeSourcePopup();
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.classList.add("ls-material-evidence-jump");
    window.setTimeout(function () {
      el.classList.remove("ls-material-evidence-jump");
    }, 1600);
  }

  // ── 1-hop 近傍グラフ（Phase 3・「グラフで見る」・「旅」の実装）───────────────
  var EVIDENCE_GRAPH_SVG_NS = "http://www.w3.org/2000/svg";

  function evidenceGraphSvgEl(tag, attrs) {
    var node = document.createElementNS(EVIDENCE_GRAPH_SVG_NS, tag);
    if (attrs) {
      for (var k in attrs) {
        if (Object.prototype.hasOwnProperty.call(attrs, k)) node.setAttribute(k, attrs[k]);
      }
    }
    return node;
  }

  function truncateGraphLabel(label, max) {
    var s = String(label == null ? "" : label);
    return s.length > max ? s.slice(0, max - 1) + "…" : s;
  }

  // 上段= upper、中央= focus、下段= lower の小型 SVG。エッジは実線のみ（candidate は
  // API 側で除外済みのため点線は使わない）。navigable な theory_component ノードのみ
  // クリック可（旅の起点。設計書 §5.4・Phase3）。
  function buildEvidenceContextGraphSvg(graph, onNodeClick) {
    var width = 320, height = 220, nodeW = 100, nodeH = 30;
    var svg = evidenceGraphSvgEl("svg", {
      viewBox: "0 0 " + width + " " + height,
      width: "100%",
      height: String(height),
      class: "evidence-chip-context-graph-svg",
    });

    var focus = graph.focus || {};
    var upper = graph.upper || [];
    var lower = graph.lower || [];
    var focusX = width / 2, focusY = height / 2;

    function layoutRow(nodes, y) {
      var n = nodes.length;
      if (!n) return [];
      var gap = width / (n + 1);
      return nodes.map(function (node, i) {
        return { node: node, x: gap * (i + 1), y: y };
      });
    }

    var upperPositions = layoutRow(upper, 22);
    var lowerPositions = layoutRow(lower, height - 22);

    function drawEdge(x1, y1, x2, y2, relationLabel) {
      svg.appendChild(evidenceGraphSvgEl("line", {
        x1: x1, y1: y1, x2: x2, y2: y2,
        class: "evidence-chip-context-graph-edge",
      }));
      if (relationLabel) {
        var text = evidenceGraphSvgEl("text", {
          x: (x1 + x2) / 2, y: (y1 + y2) / 2 - 4,
          class: "evidence-chip-context-graph-edge-label",
          "text-anchor": "middle",
        });
        text.textContent = truncateGraphLabel(relationLabel, 12);
        svg.appendChild(text);
      }
    }

    function drawNode(x, y, node, isFocus) {
      var navigable = !isFocus && node && node.navigable && node.element_type === "theory_component";
      var group = evidenceGraphSvgEl("g", {
        class: "evidence-chip-context-graph-node" + (isFocus ? " is-focus" : "") + (navigable ? " is-navigable" : ""),
        transform: "translate(" + (x - nodeW / 2) + "," + (y - nodeH / 2) + ")",
      });
      group.appendChild(evidenceGraphSvgEl("rect", {
        width: nodeW, height: nodeH, rx: 8, ry: 8,
        class: "evidence-chip-context-graph-node-rect",
      }));
      var text = evidenceGraphSvgEl("text", {
        x: nodeW / 2, y: nodeH / 2 + 4,
        class: "evidence-chip-context-graph-node-label",
        "text-anchor": "middle",
      });
      text.textContent = truncateGraphLabel((node && (node.label || node.id)) || "", 16);
      group.appendChild(text);
      if (navigable && typeof onNodeClick === "function") {
        group.style.cursor = "pointer";
        group.addEventListener("click", function () { onNodeClick(node); });
      }
      svg.appendChild(group);
    }

    upperPositions.forEach(function (p) { drawEdge(p.x, p.y + nodeH / 2, focusX, focusY - nodeH / 2, p.node.relation_label); });
    lowerPositions.forEach(function (p) { drawEdge(focusX, focusY + nodeH / 2, p.x, p.y - nodeH / 2, p.node.relation_label); });
    upperPositions.forEach(function (p) { drawNode(p.x, p.y, p.node, false); });
    drawNode(focusX, focusY, focus, true);
    lowerPositions.forEach(function (p) { drawNode(p.x, p.y, p.node, false); });

    return svg;
  }

  // [[FIGURE_N]] の解決先マークアップ。画像本体は同期関数の中で fetch できないため、
  // data-figure-fetch-url に URL を仕込んだ <img> を描き、hydrateMaterialFigures()
  // が DOM 挿入後に Authorization ヘッダ付きで取得する（学習者向け画像 endpoint も
  // 認証必須のため <img src> を直接指定できない。admin.js の図サムネイル読込と同方式）。
  function renderMaterialFigureCard(figure) {
    var caption = figure.caption || "";
    var explanation = figure.explanation || "";
    var imgUrl = figure.image_url || "";
    // Phase 3（教材ホバー+ラッチ, §5.1/IH9）: 画像付き図カードもホバー対象にするため
    // data-evidence-ref を付与し、既存データ（caption/explanation）をそのまま登録する
    // （IH2: 新規 API/LLM 呼び出しはしない）。figure_id が無い（供給元不明の figure）
    // 場合は ref を付与せずホバー対象から自然に外れる。
    var ref = figure.figure_id ? ("figure:" + normalizeMaterialEvidenceId(figure.figure_id)) : "";
    if (ref) registerMaterialEvidenceChipEntry(ref, figure, null);
    var refAttr = ref ? ' data-evidence-ref="' + escHtml(ref) + '"' : "";
    if (!imgUrl) {
      return '<figure class="material-figure"' + refAttr + '>' +
        '<span class="material-figure-placeholder material-figure-missing">この図の画像を取得できませんでした。</span>' +
        (caption ? '<figcaption class="material-figure-caption">' + escHtml(caption) + '</figcaption>' : "") +
      '</figure>';
    }
    return '<figure class="material-figure"' + refAttr + '>' +
      '<span class="material-figure-frame">' +
        '<img class="material-figure-img" data-figure-fetch-url="' + escHtml(imgUrl) + '" style="display:none" alt="' + escHtml(caption || "図") + '">' +
        '<span class="material-figure-placeholder">画像を読み込み中…</span>' +
      '</span>' +
      (caption ? '<figcaption class="material-figure-caption">' + escHtml(caption) + '</figcaption>' : "") +
      (explanation ? '<div class="material-figure-explanation">' + escHtml(explanation) + '</div>' : "") +
    '</figure>';
  }

  // renderMaterialChunk が返した HTML を DOM へ挿入した後に呼ぶ。container 内の
  // 未取得 <img data-figure-fetch-url> を Authorization ヘッダ付きで取得して差し替える。
  // container は教材区画本体 / 出典ポップアップ / ボイスパネル / レクチャースライドの
  // いずれか（呼び出し側で再構築されるたびに呼ばれるため、前回分の blob URL は
  // container 自身に積んで都度 revoke する）。figures が無い payload では
  // querySelectorAll が空になり何もしない（防御的スキップ）。
  function hydrateMaterialFigures(container) {
    if (!container || !container.querySelectorAll) return;
    if (container._materialFigureObjectUrls) {
      container._materialFigureObjectUrls.forEach(function (u) {
        try { URL.revokeObjectURL(u); } catch (e) { /* noop */ }
      });
    }
    container._materialFigureObjectUrls = [];
    container.querySelectorAll("img.material-figure-img[data-figure-fetch-url]").forEach(function (img) {
      var url = img.getAttribute("data-figure-fetch-url");
      img.removeAttribute("data-figure-fetch-url");
      if (!url) { markMaterialFigureFailed(img); return; }
      if (url.indexOf("/api/") === 0) url = url.substring(4);
      apiFetchRaw(url)
        .then(function (res) {
          if (!res.ok) throw new Error("figure image fetch failed");
          return res.blob();
        })
        .then(function (blob) {
          var objectUrl = URL.createObjectURL(blob);
          container._materialFigureObjectUrls.push(objectUrl);
          img.src = objectUrl;
          img.style.display = "";
          var placeholder = img.parentNode && img.parentNode.querySelector(".material-figure-placeholder");
          if (placeholder) placeholder.remove();
          // レクチャースライドは1画面に収める必要があるため、画像サイズ確定後に
          // 再フィットする（非レクチャー表示では #lecture-slide-stage が非表示のため no-op）。
          img.addEventListener("load", function () { fitLectureSlideContent(); }, { once: true });
        })
        .catch(function () {
          markMaterialFigureFailed(img);
        });
    });
  }

  function markMaterialFigureFailed(img) {
    img.style.display = "none";
    var placeholder = img.parentNode && img.parentNode.querySelector(".material-figure-placeholder");
    if (placeholder) {
      placeholder.textContent = "画像を表示できません";
      placeholder.classList.add("material-figure-missing");
    }
  }

  // Best available representation of an equation embed: rendered math when LaTeX
  // exists, else its reading (plain_text), else raw extracted text. "" only when
  // nothing renderable is available (issue 未解決の数式).
  function renderMaterialEquationBody(formula) {
    if (!formula) return "";
    // 第 25 周 第 5 波（IK-1008）: 壊れた復元はサーバが latex を空にして latex_withheld を立てる
    // （印と表示の可否の正本は learner_context_common.equation_display_fields）。崩れた原文も
    // 描かず、印と事実文だけを出す（文言はサーバの値・JS に直書きしない）。
    if (formula.latex_withheld) {
      var withheldMark = formula.reconstructed_mark || "";
      var withheldNote = formula.reconstructed_note || "";
      if (!withheldMark && !withheldNote) return "";
      return '<span class="ls-material-formula-withheld" data-latex-source="reconstruction">' +
        (withheldMark ? '<span class="ls-material-formula-reconstructed-mark">' + escHtml(withheldMark) + '</span>' : "") +
        (withheldNote ? '<span class="ls-material-formula-withheld-note">' + escHtml(withheldNote) + '</span>' : "") +
        '</span>';
    }
    var latex = formula.latex || formula.summary || "";
    if (latex) {
      var rendered = renderMaterialKatex(latex, true);
      // chunks.formulas[].reconstructed（PDF 由来で AI が文脈から復元した LaTeX）は
      // 抽出した式と同じ顔で出さず、控えめな印を添える。印の文字と事実文は
      // サーバ（label_vocab → core/lecture.annotate_reconstructed_formulas）が
      // reconstructed_mark / reconstructed_note に載せる — JS に日本語を直書きしない。
      // 印が来ていなければ（旧 DTO）文字無しの目印だけにする。
      if (rendered && formula.reconstructed) {
        var mark = formula.reconstructed_mark || "";
        var note = formula.reconstructed_note || "";
        return '<span class="ls-material-formula-reconstructed" data-latex-source="reconstruction"' +
          (note ? ' title="' + escHtml(note) + '"' : "") + '>' +
          rendered +
          (mark ? '<span class="ls-material-formula-reconstructed-mark"' +
            (note ? ' aria-label="' + escHtml(note) + '"' : "") + '>' + escHtml(mark) + '</span>' : "") +
          '</span>';
      }
      return rendered;
    }
    var plain = formula.plain_text || "";
    if (plain) return '<span class="ls-material-formula-plain">' + escHtml(plain) + '</span>';
    var raw = formula.raw_text || "";
    if (raw) return '<span class="ls-material-formula-raw" title="原文（未整形・要確認）">' + escHtml(raw) + '</span>';
    return "";
  }

  function renderMaterialKatex(expr, display) {
    var formula = normalizeKatexFormula(expr, display);
    if (!formula) return "";
    var cls = display ? "lecture-formula-block visible" : "lecture-formula visible";
    if (window.katex && window.EGMath) {
      try {
        return '<span class="' + cls + '">' + window.EGMath.renderToString(formula, {
          displayMode: !!display,
          throwOnError: false,
          strict: "ignore",
          trust: false,
        }) + '</span>';
      } catch (e) {
        // Fall through to escaped fallback.
      }
    }
    return '<span class="' + cls + '"><code>' + escHtml(formula) + '</code></span>';
  }

  // 地の文に $…$ / \(…\) の数式区間を含む短い文を、文は escHtml・数式は KaTeX で描く
  // （IK-0893 / IK-0894 / IK-0898。サーバは数式区間を割らずに切り詰めて渡す —
  // text_excerpt.excerpt(keep_dollar_math=True)）。数式区間の無い文は escHtml と同じ。
  function renderTextWithInlineMath(text) {
    var src = String(text || "").replace(/\\\(([\s\S]+?)\\\)/g, function (_m, expr) {
      return "$" + expr + "$";
    });
    var out = "";
    var re = /\$([^$]+)\$/g;
    var last = 0;
    var m;
    while ((m = re.exec(src)) !== null) {
      out += escHtml(src.slice(last, m.index));
      var rendered = renderMaterialKatex(m[1], false);
      out += rendered || escHtml(m[0]);
      last = re.lastIndex;
    }
    out += escHtml(src.slice(last));
    return out;
  }

  // 教材埋め込み ![[kind:id]] の id 正規化。管理画面 lsNormalizeEvidenceId
  // （admin-lecture-studio.js）と backend normalize_evidence_id
  // （core/course_content_builder.py）と**同一仕様**にする（両画面で同じ ID が同じ
  // 解決キーになることを保証。test_topic_material_evidence_items が差分を固定）。
  // 空白除去 → 先頭 [[ / 末尾 ]] を最大2回剥がす → 旧二重 "eq_" プレフィックス
  // ("eq_eq_F2" → "eq_F2") を畳み込む。
  function normalizeMaterialEvidenceId(value) {
    var s = String(value || "").trim();
    s = s.replace(/^\[\[/, "").replace(/\]\]$/, "");
    s = s.replace(/^\[\[/, "").replace(/\]\]$/, "");
    s = s.trim();
    s = s.replace(/^(?:eq_){2,}/i, "eq_");
    return s;
  }

  function normalizeMaterialLineBreaks(text) {
    return String(text || "")
      .replace(/\r\n/g, "\n")
      .replace(/\r/g, "\n")
      .replace(/<br\s*\/?>/gi, "\n");
  }

  function normalizeKatexFormula(expr, display) {
    var formula = String(expr || "").trim();
    if (!formula) return "";
    formula = formula.replace(/\\(?:nonumber|notag)\b/g, "").trim();
    var hasEnv = /\\begin\{[^{}]+\}/.test(formula);
    var hasAlignment = /(^|[^\\])&/.test(formula) || /\\\\/.test(formula);
    if (display && hasAlignment && !hasEnv) {
      formula = "\\begin{aligned} " + formula + " \\end{aligned}";
    }
    return formula;
  }

  function updateLectureControls() {
    var label = document.getElementById("lecture-segment-label");
    var progressFill = document.getElementById("lecture-progress-fill");
    var playBtn = document.getElementById("lecture-play");

    var total = lectureState.deck.length;
    var current = lectureState.currentDeckIndex + 1;

    if (label) label.textContent = "スライド " + current + " / " + total;
    if (progressFill) progressFill.style.width = (total > 0 ? (current / total * 100) : 0) + "%";

    if (playBtn) {
      playBtn.innerHTML = lectureState.playing ? "&#9646;&#9646;" : "&#9654;";
      playBtn.className = lectureState.playing ? "lecture-pause-btn" : "lecture-play-btn";
      playBtn.title = lectureState.playing ? "一時停止" : "再生";
    }
  }

  async function togglePlayPause() {
    if (lectureState.playing) {
      pausePlayback();
    } else {
      // プレイヤーバーの▶から直接再開した場合も、モードバーの「一時停止中」表示を
      // 一貫して解除する（質問のための一時停止と手動一時停止を区別しない）。
      if (lectureState.pausedForQuestion) {
        lectureState.pausedForQuestion = false;
        renderModeBar();
      }
      await startPlayback();
    }
  }

  async function startPlayback() {
    if (!lectureState.deck.length) return;
    // 音声フェッチ中の連打による多重再生を防ぐ。
    if (lectureState.loadingAudio) return;

    // 是正 F3: 「短く聴く」で畳んでいるスライドは音声を再生せず次へ送る
    // （ended 自動送りと同じ autoAdvance 経路に合流させ、進行の仕組みを増やさない）。
    // 畳みは表示の操作なので、デッキからは落とさない（◀▶ で戻れば「開く」で開ける）。
    if (isLectureSlideFolded(lectureState.currentDeckIndex)) {
      lectureState.playing = true;
      updateLectureControls();
      autoAdvance();
      return;
    }

    // 同一スライドの一時停止からの再開: 音声を取得し直さず途中から続きを再生する。
    if (lectureState.audio && !lectureState.audio.ended) {
      lectureState.playing = true;
      updateLectureControls();
      var resumePromise = lectureState.audio.play();
      if (resumePromise !== undefined) {
        resumePromise.catch(function () {
          lectureState.playing = false;
          updateLectureControls();
        });
      }
      return;
    }

    lectureState.loadingAudio = true;
    var slide = lectureState.deck[lectureState.currentDeckIndex];

    try {
      // has_audio な場合のみ TTS をフェッチする（無音スライドは無駄なリクエストを出さず
      // 即座にタイマー送りへフォールバックする）。
      var ttsData = null;
      if (slide.has_audio) {
        showLectureSlideNotice("音声を準備中…");
        try {
          var res = await apiFetch(
            "/learning/lecture/courses/" + state.courseId + "/topics/" + state.currentTopicId + "/tts",
            {
              method: "POST",
              body: JSON.stringify({ chunk_id: slide.chunk_id, slide_index: slide.slide_index, voice: "alloy" }),
            }
          );
          if (res.ok) {
            ttsData = await res.json();
          }
        } catch (_ttsErr) {
          // TTS unavailable — will fall back to simulation
        }
      }

      lectureState.playing = true;
      updateLectureControls();

      if (ttsData) {
        hideLectureSlideNotice();
        var audioSrc = "data:" + (ttsData.content_type || "audio/mp3") + ";base64," + ttsData.audio_base64;

        if (lectureState.audio) {
          lectureState.audio.pause();
          lectureState.audio = null;
        }

        lectureState.audio = new Audio(audioSrc);

        lectureState.audio.addEventListener("ended", function () {
          stopHighlighting();
          // 再開パスが終了済み音声を拾わないよう、次のスライドへ進む前に破棄する。
          lectureState.audio = null;
          autoAdvance();
        });

        lectureState.audio.addEventListener("timeupdate", function () {
          updateTimeDisplay();
          if (lectureState.audio && lectureState.audio.duration) {
            updateReadingHighlight(lectureState.audio.currentTime / lectureState.audio.duration);
          }
        });

        // 【修正・重要】自動再生エラー（ブラウザブロック）の安全なハンドリング
        var playPromise = lectureState.audio.play();
        if (playPromise !== undefined) {
          playPromise.then(function() {
            // 再生成功時
          }).catch(function(error) {
            // ブラウザに自動再生をブロックされた場合
            console.warn("Autoplay blocked by browser:", error);
            lectureState.playing = false;
            updateLectureControls();
            showLectureSlideNotice("ブラウザの制限により自動再生がブロックされました。下の「▶（再生）」ボタンを押して開始してください。", { warn: true });
          });
        }
      } else {
        // 音声キャッシュ無し（has_audio=false、または取得失敗）: タイマー送りで進行する。
        hideLectureSlideNotice();
        simulatePlayback(slide);
      }
    } catch (err) {
      lectureState.playing = false;
      updateLectureControls();
      showLectureSlideNotice("音声の再生に失敗しました。", { warn: true });
    } finally {
      lectureState.loadingAudio = false;
    }
  }

  // has_audio=false のスライドをタイマー送りで進行する（設計書 §6-4）。
  // 日本語: 300字/分（=200ms/字）、英語: 150 wpm（=400ms/word）、最低3秒。
  function simulatePlayback(slide) {
    var text = slide.spoken_text || slide.display_text || "";
    var durationMs;
    if (slide.language === "en") {
      var words = text.trim() ? text.trim().split(/\s+/).length : 0;
      durationMs = Math.max(3000, words * 400);
    } else {
      durationMs = Math.max(3000, text.length * 200);
    }
    var startTime = Date.now();

    lectureState.highlightTimer = setInterval(function () {
      var elapsed = Date.now() - startTime;
      var timeEl = document.getElementById("lecture-time");
      if (timeEl) {
        var sec = Math.floor(elapsed / 1000);
        var min = Math.floor(sec / 60);
        timeEl.textContent = min + ":" + (sec % 60 < 10 ? "0" : "") + (sec % 60);
      }

      // 音声が無い場合も推定所要時間に対する経過比で読み上げ位置を追従表示する。
      updateReadingHighlight(elapsed / durationMs);

      if (elapsed >= durationMs) {
        stopHighlighting();
        autoAdvance();
      }
    }, 200);
  }

  function pausePlayback() {
    lectureState.playing = false;
    if (lectureState.audio) {
      lectureState.pausePositionMs = Math.floor((lectureState.audio.currentTime || 0) * 1000);
      lectureState.audio.pause();
    }
    stopHighlighting();
    updateLectureControls();
  }

  function stopPlayback() {
    lectureState.playing = false;
    if (lectureState.audio) {
      lectureState.audio.pause();
      lectureState.audio = null;
    }
    lectureState.pausePositionMs = 0;
    stopHighlighting();
    updateLectureControls();
  }

  // 次のスライドへ自動送りする。チャンク境界（segment_index の変化）もデッキが
  // フラット化済みのため自然に連続する。最終スライドで onLectureComplete へ合流する。
  function autoAdvance() {
    if (lectureState.currentDeckIndex < lectureState.deck.length - 1) {
      lectureState.currentDeckIndex++;
      lectureState.currentSegmentIndex = lectureState.deck[lectureState.currentDeckIndex].segment_index;
      renderLectureStage();
      updateLectureControls();
      if (lectureState.playing) startPlayback();
    } else {
      lectureState.playing = false;
      updateLectureControls();
      onLectureComplete();
    }
  }

  // レクチャー最終スライド到達時、テキストパスと同じ確認フローへ合流する。
  // 下段（チャット）は畳んでいるので、完了バナーはスライドステージとプレイヤーの間に出す。
  function onLectureComplete() {
    var mn = document.querySelector(".mn");
    var player = document.getElementById("lecture-player");
    if (!mn || !player || document.getElementById("lecture-complete-banner")) return;
    var next = getNextTopic();
    // G1-4: 最終トピックでも「確認して完了」で同じ確認問題フローに合流させ、
    // 確認後の完了カードへ繋ぐ（レクチャーを黙って終わらせない）。
    var label = next ? "確認問題に進む" : "確認して完了";
    var banner = document.createElement("div");
    banner.className = "lecture-complete";
    banner.id = "lecture-complete-banner";
    banner.innerHTML = '<span>このトピックのレクチャーは以上です。</span>' +
      '<button class="suggest-btn" id="lecture-complete-next">' + label + '</button>';
    mn.insertBefore(banner, player);
    var btn = document.getElementById("lecture-complete-next");
    if (btn) btn.addEventListener("click", openCheckModal);
    // 分野の地図 (Issue F-2 導線2): 講義の章末 (章の最後のトピックのレクチャーを
    // 聴き終えたとき) にサマリーの末尾で「地図で現在地を見る」を提示する。
    // 章の途中のトピックでは出さない (完了時の導線1がその役を持つ)。
    // gap5(将来対応): 本アプリに明示的な「章末サマリー画面」が無いため、導線2は章末を
    // 跨ぐ完了とこのレクチャー完了バナーで代替している。章末サマリー UI ができたら
    // その画面へ移設するのが本来形 (issue の付随項目5)。
    var lectureTopic = getCurrentTopic();
    var lectureNext = getNextTopic();
    var chapterDone = lectureTopic &&
      (!lectureNext || lectureNext.chapter_index !== lectureTopic.chapter_index);
    if (window.AtlasCues && chapterDone) {
      window.AtlasCues.showCue("chapter_end", {
        container: banner,
        text: "この章のレクチャーはここまでです。",
        focusTopicId: lectureTopic.id,
        focusLabel: lectureTopic.title,
      });
    }
  }

  // ◀/▶ = デッキ上のスライド移動（チャンク境界をまたいで連続。頭出し・停止して切替）。
  function prevSegment() {
    if (lectureState.currentDeckIndex > 0) {
      stopPlayback();
      lectureState.currentDeckIndex--;
      lectureState.currentSegmentIndex = lectureState.deck[lectureState.currentDeckIndex].segment_index;
      renderLectureStage();
      updateLectureControls();
    }
  }

  function nextSegment() {
    if (lectureState.currentDeckIndex < lectureState.deck.length - 1) {
      stopPlayback();
      lectureState.currentDeckIndex++;
      lectureState.currentSegmentIndex = lectureState.deck[lectureState.currentDeckIndex].segment_index;
      renderLectureStage();
      updateLectureControls();
    }
  }

  function stopHighlighting() {
    if (lectureState.highlightTimer) {
      clearInterval(lectureState.highlightTimer);
      lectureState.highlightTimer = null;
    }
  }

  function updateTimeDisplay() {
    if (!lectureState.audio) return;
    var timeEl = document.getElementById("lecture-time");
    if (timeEl) {
      var sec = Math.floor(lectureState.audio.currentTime);
      var min = Math.floor(sec / 60);
      timeEl.textContent = min + ":" + (sec % 60 < 10 ? "0" : "") + (sec % 60);
    }
  }

  // ── レクチャー一時停止からの再開（案①・§15）────────────────────────
  // 講義中の質問は通常 composer（sendMessage）に一本化されており、第2 composer
  // （旧 lecture-chat-popup）は廃止済み。モードバーの「▶ 再開」・プレイヤーバーの
  // ▶ ボタンの双方から呼べるよう、一時停止フラグの解除と再生開始をここへ集約する。
  function resumeLecture() {
    lectureState.pausedForQuestion = false;
    renderModeBar();
    startPlayback();
  }

  // ── 教材区画の自動圧縮/復元（機能2） ─────────────────────────────
  // チャット送信時に教材区画（上段）を一時的に畳んで対話の可視領域を広げ、
  // 対話の外側をクリックしたら元の比率へ戻す。ユーザーが分割ハンドルで手動調整した
  // 高さ（localStorage）には一切書き込まない（あくまで一時的な UI 状態）。
  function collapseMaterialForChat() {
    if (isDiscussMode()) return;
    var region = document.getElementById("material-region");
    if (!region || region.offsetParent === null) return; // 非表示（レクチャーモード等）なら何もしない
    if (_matCollapse.active) return;
    var COLLAPSED = 120;
    var h = region.getBoundingClientRect().height;
    if (h <= COLLAPSED + 20) return; // 畳む価値がないほど既に小さい

    _matCollapse.gen++;
    _matCollapse.prevPx = Math.round(h);
    _matCollapse.hadInline = !!region.style.height;

    region.style.height = h + "px";
    region.style.maxHeight = "none";
    // flex-shrink は 1 のまま（0 0 auto にしない）: 画面が低いときに上段が縮んで
    // 下段（会話・composer）を押し出さないようにする。
    region.style.flex = "0 1 auto";
    void region.offsetHeight; // 強制リフロー（transition を効かせるため）
    region.classList.add("mr-animating");
    region.style.height = COLLAPSED + "px";
    _matCollapse.active = true;
  }

  function restoreMaterialRegion() {
    if (isDiscussMode()) return;
    if (!_matCollapse.active) return;
    _matCollapse.active = false;
    var region = document.getElementById("material-region");
    if (!region) return;
    // 後始末を行う setTimeout のクロージャが _matCollapse の可変フィールドを後から
    // 読むと、この 250ms の間に次の collapseMaterialForChat が呼ばれて値が
    // 上書きされてしまう（hadInline の取り違え・新サイクルの mr-animating を
    // 誤って剥がす）。呼び出し時点の値をローカルへ退避し、gen で世代不一致なら
    // 何もしない。
    var hadInline = _matCollapse.hadInline;
    var myGen = _matCollapse.gen;
    region.style.height = _matCollapse.prevPx + "px";
    setTimeout(function () {
      if (_matCollapse.gen !== myGen) return; // 新しい圧縮サイクルが既に開始済み
      region.classList.remove("mr-animating");
      if (!hadInline) {
        // 畳む前が手動調整済みでなければ CSS 既定（max-height 42%）に戻す。
        region.style.height = "";
        region.style.maxHeight = "";
        region.style.flex = "";
      }
    }, 250);
  }

  // ── 分割ハンドル ─────────────────────────────────────────────────
  // 教材区画（上段）と下段（読み上げ行＋ホワイトボード）の比率をドラッグで調整する。
  // 高さは localStorage に保存し、次回以降も同じ比率で表示する。
  var SPLIT_STORAGE_KEY = "eg_material_split_px";

  function initSplitHandle() {
    var handle = document.getElementById("split-handle");
    var region = document.getElementById("material-region");
    if (!handle || !region) return;
    var mn = region.parentElement;

    function applyHeight(px) {
      var max = Math.max(120, (mn.clientHeight || window.innerHeight) * 0.75);
      px = Math.max(80, Math.min(px, max));
      region.style.height = px + "px";
      region.style.maxHeight = "none";
      // flex-shrink は 1 のまま（0 0 auto にしない）: ウィンドウを低くしても上段が
      // 自動的に縮み、下段（会話・モードバー・composer）が主カラムから押し出されない。
      // px 値の再クランプを待たずに CSS 側で収まるのがねらい。
      region.style.flex = "0 1 auto";
      return px;
    }

    // 保存済みの高さを復元（未保存なら CSS 既定の max-height 42% のまま）。
    var saved = parseInt(localStorage.getItem(SPLIT_STORAGE_KEY) || "", 10);
    if (saved > 0) applyHeight(saved);

    var dragging = false, startY = 0, startH = 0;
    handle.addEventListener("pointerdown", function (e) {
      if (isDiscussMode()) return;
      // 手動でハンドルを掴んだら機能2の自動圧縮制御を放棄する（以後は従来どおり手動値が
      // localStorage に保存される）。
      if (_matCollapse.active) {
        _matCollapse.active = false;
        region.classList.remove("mr-animating");
      }
      dragging = true;
      startY = e.clientY;
      startH = region.getBoundingClientRect().height;
      handle.classList.add("dragging");
      if (handle.setPointerCapture) handle.setPointerCapture(e.pointerId);
      e.preventDefault();
    });
    handle.addEventListener("pointermove", function (e) {
      if (!dragging) return;
      applyHeight(startH + (e.clientY - startY));
    });
    function endDrag() {
      if (!dragging) return;
      dragging = false;
      handle.classList.remove("dragging");
      var h = Math.round(region.getBoundingClientRect().height);
      try { localStorage.setItem(SPLIT_STORAGE_KEY, String(h)); } catch (_) { /* noop */ }
    }
    handle.addEventListener("pointerup", endDrag);
    handle.addEventListener("pointercancel", endDrag);
  }

  // ── Init ───────────────────────────────────────────────────────────
  async function initApp() {
    if (!state.token) {
      renderAuth();
      return;
    }
    setupRoleUI();
    initTabs();
    initInput();
    initInspectMode();
    // インスペクト・モード（学習UI再編 Phase 2, §5.2）: ログイン時に1回だけ
    // フェッチしてキャッシュする（ホバーごとの API コールはしない）。
    fetchUiAnchorsOnce();
    // LLM 応答のストリーミング Phase 3-a（§3.4 / ST9）: 機能フラグもログイン後に
    // 1回だけ取得する。取得できなければ従来の JSON 経路のみ（fail-to-current）。
    fetchClientFeaturesOnce();
    initMaterialHoverLatch(); // 教材ホバー + ラッチ（学習UI再編 Phase 3）
    initSymbolLookup(); // 記号の「直前の定義」（概念レジストリ P3-5, §7）
    initDiscussUI();
    // 動かして確かめる（検証シミュレーション v1.1, docs/features/simulation_bridge_design.md §14.4）:
    // 本人が押したときだけ開く。文脈は DI で読む（document_id はトピック教材の焦点論文）。
    // 手法のカード Phase 4（method_cards_design.md §8.2 / §9）: 学習者モードでも同じ部品を使う。
    // 開くのは本人が押したときだけ（降下路の操作のラベル）。「尋ねる」は対話欄へフォーカスを戻す。
    if (window.MethodCard && window.MethodCard.init) {
      window.MethodCard.init({
        apiFetch: apiFetch,
        focusComposer: function () {
          const input = document.getElementById("chat-input");
          if (input) input.focus();
        },
      });
    }
    if (window.SimulationLab && window.SimulationLab.init) {
      window.SimulationLab.init({
        apiFetch: apiFetch,
        getCourseId: function () { return state.courseId || ""; },
        getTopicId: function () { return state.currentTopicId || ""; },
        getDocumentId: function () { return state.topicMaterialDocumentId || null; },
        escHtml: escHtml,
      });
    }
    // discuss モード（論文と話す）: discuss.js が現在アプリの表示コースを読める
    // ようにする DI（着地モーダルのコース一致ガードの防御の二重化に使う）。
    if (window.Discuss && window.Discuss.init) {
      window.Discuss.init({
        getActiveCourseId: function () { return state.courseId; },
        // 理解サイクル Phase 1（精読モード, §5.3）: discuss.js は localStorage を
        // 直接触らず、この DI 経由でだけ読む。
        isPrecisionReading: function (courseId) { return isPrecisionReadingOn(courseId); },
      });
    }
    // discuss 会話ファースト・レイアウト（学習UI再編）: 開幕カードの開閉トグルと、
    // 教材ヘッダのクリックでの開閉（ボタン以外への click のみ・二重トグル防止に
    // stopPropagation）を配線する。
    var discussOpeningToggle = document.getElementById("discuss-opening-toggle");
    if (discussOpeningToggle) {
      discussOpeningToggle.addEventListener("click", function (e) {
        e.stopPropagation();
        toggleDiscussOpening();
      });
    }
    var materialHeaderEl = document.getElementById("material-header");
    if (materialHeaderEl) {
      materialHeaderEl.addEventListener("click", function (e) {
        if (!isDiscussMode()) return;
        var appEl = document.querySelector(".app");
        if (!appEl || !appEl.classList.contains("discuss-chat-active")) return;
        if (e.target.closest && e.target.closest("button")) return;
        toggleDiscussOpening();
      });
    }
    applyDiscussLayout();
    initSelectionAnchor();
    initQuickAnchorStrip(); // 理解サイクル Phase 1（ANCHOR, §5.4）: 常設ストリップの配線
    initMarginMarks(); // 帰還の扉 §2.3: 欄外の印トグルの配線（1度だけ）
    initLogout();
    initGroups();
    initLectureMode();
    initSplitHandle();
    // component/claim 引用チップのクリック配線（教材区画・出典ポップアップ・ボイスパネル・
    // レクチャースライドの複数箇所から renderMaterialChunk が呼ばれるため、document への
    // 委譲リスナー1本にまとめる。1度だけ登録）。
    initMaterialEvidenceChipDelegation();
    // Phase P-1: 「わたしの地図」から問いの軌跡へ戻る導線 (openTrajectory) を一度だけ登録する。
    if (window.PersonalMap) window.PersonalMap.init({ openTrajectory: openTrajectory });
    // Phase P-3: 最上位「わたしの地図」パネル。openTrajectory は将来のノード詳細導線用（任意）。
    if (window.PersonalMapHome) window.PersonalMapHome.init({ openTrajectory: openTrajectory });
    var myMapBtn = document.getElementById("my-map-btn");
    if (myMapBtn) {
      myMapBtn.addEventListener("click", function () {
        if (window.PersonalMapHome) { state.personalMapSeen = true; window.PersonalMapHome.open(); }
      });
    }
    // コーパス回遊層（corpus_roaming_design.md §4.2）: 「論文の海」オーバーレイ。
    // 入口はサイドバーの常設ボタンだけで、ここでは自動で開かない（CR5）。
    if (window.CorpusSea) window.CorpusSea.init({});
    // 外部 AI 転送の常設事実文（docs/features/disclosure_axes_design.md, DA2/DA3）:
    // 入力欄・音声パネルの担体（data-disclosure-note）を1回の取得で埋める。文言は
    // サーバが正本（provider は実行時の設定から差し込まれる）で、取得に失敗したら
    // 何も描かない（fail-soft）。ポーリングしない。
    if (window.DisclosureNote) window.DisclosureNote.init({ apiFetch: apiFetch });
    // 主権台帳 v1「わたしの記録」パネル（trace_registry_sovereignty_ledger_design.md §3.4）。
    if (window.MyRecords) window.MyRecords.init({});
    var myRecordsBtn = document.getElementById("my-records-btn");
    if (myRecordsBtn) {
      myRecordsBtn.addEventListener("click", function () {
        if (window.MyRecords) window.MyRecords.open();
      });
    }
    await initCourseSelector();
    loadInvitationBadge();
    // 分野の地図 (Issue F-2 導線4): 初回ログイン時のみ L1 を俯瞰位置で自動表示する。
    // フラグはサーバに永続化され、再ログイン・別端末でも繰り返さない。
    if (window.AtlasCues) window.AtlasCues.maybeAutoOpenFirstLogin();
  }

  // Boot
  document.addEventListener("DOMContentLoaded", function () {
    renderAuth();
    if (state.token) initApp();
  });
})();
