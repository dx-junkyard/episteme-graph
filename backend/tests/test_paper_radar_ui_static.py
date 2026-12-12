"""論文レーダー（教材起点の類似論文探索と比較分析）のフロント静的ガードレール。

正本: `docs/features/paper_radar_design.md`（不変条項 PR1〜PR8、§4 UI）。

固定するのは以下:

- モジュールが ES5 で書かれ、`window.PaperRadar`（init / openModal）を公開し、
  DI 注入元（admin.js）より前に読み込まれること（開発ルール5・admin 系 JS の共通規約）。
- 管理UI 3点セットの第3点 — モーダル系6つの `data-ui-anchor` 担体（radar-modal /
  radar-distance / radar-search / radar-compare / radar-ingest / radar-provenance）と、
  admin.js 側の行メニュー担体（materials.row-radar）が実在すること。
- arXiv 出所の後付け登録: 推定を推定として言い、自動登録はタイトル一致時に1回だけ、
  一致しないときは両タイトルを並置したうえで教員の明示確認を経ること。
  `can_register === false` のときは登録導線を出さないこと。
- PR1: 起点は教材1件（`document_ref` を渡す）で、候補を保存・キャッシュしないこと。
- PR2: 距離帯はサーバの `distance_label` を素通しで描くこと。クライアントに
  閾値（0.45 / 0.30 等）も「距離キー → 帯ラベル」の変換表も持たないこと。
  ラベルの無い候補は最遠帯に混ぜず「距離を判定できませんでした」区画へ分けること。
- PR3: 取り込みは既存の弁のみ（5件以下＝`/ingest` / 6件以上＝`/ingest-batch`）で、
  境界定数・確認事実文・許可ドメイン未設定の案内が分野購読モーダルと同一であること。
- PR4: 比較文は「AI 推定」と明示し、`caveat` はサーバの文字列をそのまま出すこと
  （クライアントで注意書きを発明しない）。逐語引用を必ず添えること。
- PR5: 検索も比較も明示操作のみ（ポーリング・自動検索・自動オープンをしない）。
- PR7: 検索条件と `closed_world_note` を候補一覧の上に常時表示し、他の帯の候補を
  折りたたみで保持する（候補を捨てない）。空一覧を「近い論文が無い」と偽らない。

- arXiv 側のアクセス制限（HTTP 429）: 条件欄の先頭に枠付きバナーを出し、見出しは静的文
  （数字なし）・理由の本文はサーバの事実文のみ。解除はサーバが明示的に false を返した
  ときだけで、制限中は「候補が見つかりませんでした」を出さない（§14.8）。

すべて静的解析（部分文字列・正規表現）。外部 API / 実 DOM は使わない。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = ROOT / "frontend" / "public"
ADMIN_HTML = FRONTEND_DIR / "admin.html"
ADMIN_JS = FRONTEND_DIR / "js" / "admin.js"
RADAR_JS = FRONTEND_DIR / "js" / "admin-paper-radar.js"

# モーダル側（admin-paper-radar.js）が担う5件。
MODAL_ANCHORS = (
    "materials.radar-modal",
    "materials.radar-distance",
    "materials.radar-format",
    "materials.radar-search",
    "materials.radar-compare",
    "materials.radar-ingest",
    "materials.radar-provenance",
)
# 行メニュー側（admin.js）が担う1件。合計6件。
ROW_ANCHOR = "materials.row-radar"

_ANCHOR_RE = re.compile(r'data-ui-anchor(?:="|",\s*")([^"]+)"')


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _strip_comments(src: str) -> str:
    """コメントを落としたソース（禁止語の検査は実コードだけを対象にする）。"""
    without_block = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"^\s*//.*$", "", without_block, flags=re.M)


def _extract_function(src: str, name: str) -> str:
    marker = "function " + name + "("
    assert marker in src, f"{name} が見つかりません"
    after = src.split(marker, 1)[1]
    return after.split("\n  function ")[0]


# ---------------------------------------------------------------------------
# ① モジュールの存在と公開 API
# ---------------------------------------------------------------------------


class TestModuleWiring:
    def test_module_file_exists(self):
        assert RADAR_JS.exists(), "admin-paper-radar.js が見つかりません"

    def test_public_api_surface(self):
        src = _read(RADAR_JS)
        assert "window.PaperRadar = {" in src
        start = src.index("window.PaperRadar = {")
        block = src[start : src.index("\n  };", start)]
        for method in ("init:", "openModal:", "close:"):
            assert method in block, f"{method} が公開 API に無い"

    def test_admin_html_loads_the_script(self):
        assert "js/admin-paper-radar.js" in _read(ADMIN_HTML)

    def test_script_loads_before_admin_js(self):
        """DI 注入元（admin.js）より前に読み込む（他の DI モジュールと同じ慣例）。"""
        src = _read(ADMIN_HTML)
        assert src.index("js/admin-paper-radar.js") < src.index("js/admin.js")

    def test_admin_js_injects_dependencies(self):
        src = _read(ADMIN_JS)
        assert "window.PaperRadar.init({" in src
        # 受理後の合流点を DI で渡す（モジュール側に第2の実装を作らない — PD2）。
        block = src[src.index("window.PaperRadar.init({") :][:400]
        assert "onUploadAccepted: handleUploadAccepted" in block
        assert "apiFetch: apiFetch" in block
        assert "escHtml: escHtml" in block

    def test_admin_js_opens_modal_from_row_menu_button(self):
        src = _read(ADMIN_JS)
        assert '.admin-radar-doc-btn' in src
        assert "window.PaperRadar.openModal(" in src

    def test_row_button_requires_document_id(self):
        """document_id の無い行にはレーダー入口を出さない（landscape と同じガード）。"""
        src = _read(ADMIN_JS)
        start = src.index("var radarBtn = ")
        block = src[start : src.index(': "";', start)]
        assert "m.document_id" in block
        # 2026-09-06: ⋯ メニュー項目（ls-menu-item）ではなく行のアイコンボタン。
        assert 'class="admin-action-btn material-row-icon-btn admin-radar-doc-btn"' in block
        assert "ls-menu-item" not in block
        assert "📡" in block
        assert 'aria-label="近い論文を探す"' in block
        assert 'data-ui-anchor="materials.row-radar"' in block

    def test_row_button_sits_outside_the_more_menu(self):
        """レーダーとグラフレビューは行に直接並び、⋯ メニューのパネル内には入れない。"""
        src = _read(ADMIN_JS)
        cell = src.index('<div class="materials-action-cell">')
        panel = src.index('<div class="ls-menu material-more-panel" hidden>', cell)
        panel_end = src.index("deleteBtn +", panel)
        row_part = src[cell:panel]
        panel_part = src[panel:panel_end]
        assert "graphReviewBtn +" in row_part and "radarBtn +" in row_part
        assert "graphReviewBtn" not in panel_part and "radarBtn" not in panel_part
        # 並び順: パイプライン実行 → グラフレビュー → レーダー → ⋯
        assert row_part.index("materialPipelineMenuHtml(m)") < row_part.index("graphReviewBtn +") \
            < row_part.index("radarBtn +") < row_part.index("material-more-trigger")

    def test_logical_anchor_for_locate_is_registered(self):
        """Copilot 道案内の論理ID（data-ui-anchor とは別系統）。行のボタンを直接指す。"""
        src = _read(ADMIN_JS)
        assert "paper_radar_row_menu" not in src
        assert "paper_radar_row_button:" in src
        start = src.index("paper_radar_row_button:")
        block = src[start : start + 300]
        assert ".admin-radar-doc-btn" in block


# ---------------------------------------------------------------------------
# ② UI アンカー担体（管理UI 3点セットの第3点）
# ---------------------------------------------------------------------------


class TestUiAnchors:
    def setup_method(self):
        self.radar_anchors = _ANCHOR_RE.findall(_read(RADAR_JS))
        self.admin_anchors = _ANCHOR_RE.findall(_read(ADMIN_JS))

    def test_modal_anchors_have_a_carrier(self):
        missing = [a for a in MODAL_ANCHORS if a not in self.radar_anchors]
        assert missing == [], f"data-ui-anchor 担体が無いアンカー: {missing}"

    def test_row_anchor_has_a_carrier(self):
        assert ROW_ANCHOR in self.admin_anchors

    def test_each_anchor_used_once(self):
        """1属性1ID 規約: 同じ論理IDを複数の担体に付けない。"""
        blob = self.radar_anchors + self.admin_anchors
        for anchor in MODAL_ANCHORS + (ROW_ANCHOR,):
            count = blob.count(anchor)
            assert count == 1, f"{anchor} の担体が {count} 箇所"

    def test_modal_anchor_is_on_the_overlay(self):
        src = _read(RADAR_JS)
        assert 'overlay.id = "paper-radar-modal";' in src
        assert (
            'overlay.setAttribute("data-ui-anchor", "materials.radar-modal");' in src
        )

    def test_radar_ids_do_not_collide_with_discovery(self):
        """要素 id は pr- プレフィックス（pd- と衝突させない）。"""
        src = _read(RADAR_JS)
        assert 'id="pd-' not in src
        assert 'getElementById("pd-' not in src


# ---------------------------------------------------------------------------
# ③ ES5（開発ルール5）
# ---------------------------------------------------------------------------


class TestEs5:
    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_no_arrow_functions(self):
        assert "=>" not in self.src

    def test_no_const_or_let(self):
        assert re.search(r"(^|[^\w.$])const\s+\w", self.src) is None
        assert re.search(r"(^|[^\w.$])let\s+\w", self.src) is None

    def test_no_template_literals_or_class(self):
        assert "`" not in self.src
        assert re.search(r"(^|[^\w.$])class\s+\w", self.src) is None

    def test_no_promise_finally(self):
        assert ".finally(" not in self.src


# ---------------------------------------------------------------------------
# ④ PR1 / PR8: 起点は教材1件・document_ref を渡す
# ---------------------------------------------------------------------------


class TestSeedScoping:
    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_seed_is_fetched_for_the_opened_document(self):
        body = _extract_function(self.src, "loadSeed")
        assert '"/admin/discovery/radar/seed?document_ref="' in body
        assert "encodeURIComponent(documentId)" in body

    def test_search_posts_document_ref_and_distance(self):
        body = _extract_function(self.src, "runSearch")
        assert '"/admin/discovery/radar/search"' in body
        assert "document_ref: state.documentId" in body
        assert "distance: state.distance" in body

    def test_open_modal_requires_a_document_id(self):
        body = _extract_function(self.src, "openModal")
        assert "if (!documentId) return;" in body

    def test_no_learner_endpoints(self):
        """PR8: 学習者向け API を叩かない（教員専用の層）。"""
        assert "/learning/" not in _strip_comments(self.src)

    def test_missing_arxiv_id_is_stated_not_faked(self):
        assert (
            "この教材は arXiv 由来として登録されていないため、カテゴリを指定してください。"
            in self.src
        )

    def test_category_source_is_always_labelled(self):
        for label in ("arXiv のカテゴリから取得", "分野購読の条件から取得", "カテゴリを入力してください"):
            assert label in self.src, f"カテゴリ供給元ラベルが無い: {label}"

    def test_seed_note_is_rendered(self):
        """PR7: サーバが返した縮退の事実文（`seed.note`）を落とさない。

        ここを落とすと、arXiv からカテゴリを引けなかった回に画面へ残るのは
        「カテゴリが未指定です」と「候補が見つかりませんでした」だけになり、
        条件ゼロで検索が成立しなかったことが「近い論文が無い」と読めてしまう。
        """
        body = _extract_function(self.src, "renderSeed")
        assert "seed.note" in body, "seed.note を描画していない"
        assert 'id="pr-seed-note"' in body

    def test_seed_note_survives_a_search(self):
        """検索レスポンスで事実文を消さない。

        検索経路は seed の arXiv 取得を省くため `note` が付かない。ここで上書きすると
        「検索を押したら理由の説明だけ消えて 0 件が残る」画面になる。
        """
        body = _extract_function(self.src, "applySeedMeta")
        assert "previousNote" in body
        assert "state.seed.note = previousNote" in body

    def test_seed_note_text_comes_from_the_server(self):
        """縮退の理由をクライアントで発明しない（文言はサーバの事実文のみ）。"""
        code = _strip_comments(self.src)
        for invented in ("混雑", "レート", "取得できな"):
            assert invented not in code, f"縮退理由の文言をフロントに持っている: {invented}"


# ---------------------------------------------------------------------------
# ⑤ PR2: 距離帯は素通し・閾値表を持たない
# ---------------------------------------------------------------------------


class TestDistanceBands:
    def setup_method(self):
        self.src = _read(RADAR_JS)
        self.code = _strip_comments(self.src)

    def test_distance_label_is_rendered_verbatim(self):
        body = _extract_function(self.src, "candidateCardHtml")
        assert "candidate.distance_label" in body
        # ラベルを組み立て直さない（サーバ文字列 + 見出しの連結だけ）。
        assert "distance_label =" not in body

    def test_no_threshold_literals(self):
        for banned in ("0.45", "0.30", "0.60", "0.50", "cosine", "similarity"):
            assert banned not in self.code, f"閾値・生値の痕跡: {banned}"

    def test_no_distance_key_to_band_label_table(self):
        """near / mid / far → 帯ラベルの変換表をクライアントに持たない。"""
        for key in ("near", "mid", "far"):
            pattern = r'["\']?' + key + r'["\']?\s*:\s*"(近い|中間|遠い)"'
            assert re.search(pattern, self.code) is None, f"帯ラベル変換表がある: {key}"

    def test_unmeasured_candidates_get_their_own_section(self):
        assert "距離を判定できませんでした" in self.src
        body = _extract_function(self.src, "groupCandidatesByBand")
        # ラベルが無ければ帯に混ぜず unmeasured へ寄せる（最遠帯に化けさせない）。
        assert "unmeasured.push(candidate)" in body

    def test_other_bands_are_kept_folded(self):
        body = _extract_function(self.src, "bandSectionHtml")
        assert "<details" in body
        assert "OTHER_BAND_HEAD" in body
        assert "他の距離の候補 " in self.src

    def test_open_bands_are_remembered_across_rerenders(self):
        """比較結果の描き直しで、教員が開いた帯を畳まない（候補を隠さない）。"""
        body = _extract_function(self.src, "bandIsOpen")
        assert "state.openBands" in body
        assert "bindBandToggles(node);" in _extract_function(self.src, "renderCandidates")

    def test_banding_unavailable_is_stated(self):
        body = _extract_function(self.src, "renderQueryNote")
        assert "state.banding" in body
        assert "available === false" in body

    def test_banding_unavailable_falls_back_to_flat_list(self):
        body = _extract_function(self.src, "renderCandidates")
        assert "available === false" in body

    def test_no_numeric_scores_are_read(self):
        for banned in (".confidence", ".score", "confidence_label", "類似度", "一致度"):
            assert banned not in self.code, f"数値スコアの痕跡: {banned}"


# ---------------------------------------------------------------------------
# ⑥ PR4: 比較分析は AI 推定・caveat はサーバの文字列
# ---------------------------------------------------------------------------


class TestCompareAnalysis:
    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_compare_posts_selected_ids_only(self):
        body = _extract_function(self.src, "runCompare")
        assert '"/admin/discovery/radar/compare"' in body
        assert "arxiv_ids: ids" in body
        assert "document_ref: state.documentId" in body

    def test_compare_is_capped_at_ten(self):
        assert re.search(r"var COMPARE_MAX = 10;", self.src)
        body = _extract_function(self.src, "renderCompareControl")
        assert "ids.length > COMPARE_MAX" in body
        assert "button.disabled" in body

    def test_compare_button_disabled_without_selection_and_states_reason(self):
        body = _extract_function(self.src, "renderCompareControl")
        assert "!ids.length" in body
        assert "COMPARE_NONE_SELECTED_NOTICE" in body
        assert "比較する論文を選択してください" in self.src
        assert "一度に比較できるのは " in self.src

    def test_compare_block_is_labelled_as_ai_estimate(self):
        assert "起点論文との違い（AI 推定）" in self.src

    def test_caveat_is_rendered_from_the_server_value(self):
        body = _extract_function(self.src, "compareBlockHtml")
        assert "item.caveat" in body
        # クライアント側に独自の注意書き定数を持たない（サーバ固定文の正本を偽らない）。
        assert "本文は確認されていません" not in _strip_comments(self.src)

    def test_differences_carry_verbatim_quotes(self):
        body = _extract_function(self.src, "compareBlockHtml")
        assert "diff.evidence_quote" in body
        assert "diff.statement" in body

    def test_skipped_and_notes_are_surfaced(self):
        body = _extract_function(self.src, "applyCompareResult")
        assert "data.skipped" in body
        assert "data.notes" in body
        assert "skip.detail" in body

    def test_compare_errors_show_server_detail(self):
        body = _extract_function(self.src, "runCompare")
        assert "detailText(err," in body
        assert "function detailText" in self.src

    def test_compare_results_are_not_persisted(self):
        """結果はレスポンス限り（localStorage 等へ保存しない — PR4）。"""
        code = _strip_comments(self.src)
        assert "localStorage" not in code
        assert "sessionStorage" not in code

    # ── 重なり / 違いの2区画化 ────────────────────────────────────────────

    def test_compare_sections_have_fixed_heads(self):
        """「同じ内容」と「別の知識」を同じ箇条書きに混ぜない（主語を分ける）。"""
        assert "≒ 重なっていそうな要素 — 別の表現・文脈で同じ内容" in self.src
        assert "✚ 異なっていそうな要素 — 関連するが別の知識" in self.src

    def test_compare_overlaps_are_rendered_when_returned(self):
        body = _extract_function(self.src, "compareBlockHtml")
        assert "item.overlaps || []" in body
        assert "overlap.statement" in body
        assert "overlap.evidence_quote" in body
        # component_label は空文字で来ることがあるので有無を必ず見る。
        assert "overlap.component_label" in body

    def test_compare_falls_back_to_common_ground_without_overlaps(self):
        """overlaps を返さない旧レスポンスでも共通点を落とさない（後方互換）。"""
        body = _extract_function(self.src, "compareBlockHtml")
        assert "} else if (item.common_ground && !isNone) {" in body
        assert "COMPARE_COMMON_HEAD" in body

    def test_compare_empty_notice_needs_both_sections_empty(self):
        body = _extract_function(self.src, "compareBlockHtml")
        assert "!overlaps.length && !item.common_ground" in body
        assert "比較できる違いは返されませんでした。" in self.src

    def test_compare_quotes_are_collapsed_not_dropped(self):
        """逐語引用は畳むが省かない（PR4: 引用を必ず添える）。"""
        body = _extract_function(self.src, "compareQuoteHtml")
        assert "<details" in body
        assert "COMPARE_QUOTE_SUMMARY" in body
        assert "根拠（要旨からの逐語引用）" in self.src
        # 常時表示の「引用: 」前置きは details に置き換えた（二重表示にしない）。
        assert "COMPARE_QUOTE_HEAD" not in self.src

    def test_compare_difference_aspect_is_shown_as_a_chip(self):
        body = _extract_function(self.src, "compareBlockHtml")
        assert "diff.aspect" in body
        assert "compareItemChipHtml(" in body


# ---------------------------------------------------------------------------
# ⑥-b 重なり・差分表示（landing / overlap_components / new_facets）
#     いずれもサーバが付けたラベルの素通し。数値・閾値をクライアントに持たない。
# ---------------------------------------------------------------------------


class TestOverlapAndFacetDisplay:
    def setup_method(self):
        self.src = _read(RADAR_JS)
        self.code = _strip_comments(self.src)

    def test_legend_declares_symbols_and_estimation(self):
        """記号の意味と「推定である」ことを一覧の先頭で1回だけ宣言する。"""
        assert "≒ 重なり = 既存の部品・語彙と同じ内容を扱っていそう" in self.src
        assert "✚ 新しい面 = 起点論文が触れていない主題に近そう" in self.src
        assert (
            "いずれもタイトル・要旨からの推定です（取り込み後の解析・教員確認で確定します）"
            in self.src
        )

    def test_legend_is_rendered_once_before_the_bands(self):
        body = _extract_function(self.src, "renderCandidates")
        assert "var html = relationLegendHtml();" in body
        assert 'id="pr-relation-legend"' in self.src

    def test_legend_is_gated_by_actual_signals(self):
        """関係の注記が1件も無い検索では凡例ごと出さない。"""
        legend = _extract_function(self.src, "relationLegendHtml")
        assert "if (!hasRelationSignals()) return" in legend
        body = _extract_function(self.src, "hasRelationSignals")
        assert "candidate.landing" in body
        assert "candidate.overlap_components" in body
        assert "candidate.new_facets" in body

    def test_landing_line_uses_server_labels_only(self):
        body = _extract_function(self.src, "landingLineHtml")
        for key in (
            "landing.node_label",
            "landing.region_label",
            "landing.nearness_label",
            "landing.skeleton_version",
        ):
            assert key in body, f"着地行がサーバの {key} を読んでいない"
        assert "取り込むと: " in self.src
        assert "の近くに落ちそうです" in self.src
        # 骨格の版を伏せない（VA8: 閉世界の言明は版を明示する）。
        assert "骨格 版" in self.src

    def test_landing_line_is_optional(self):
        body = _extract_function(self.src, "landingLineHtml")
        assert 'if (!landing || !landing.node_label) return "";' in body

    def test_chips_state_overlap_and_new_facet_in_fixed_words(self):
        assert "≒ 部品「" in self.src
        assert "」と重なりそう" in self.src
        assert "✚ 「" in self.src
        assert "」の近く（起点論文は未言及）" in self.src
        assert "〈推定〉" in self.src

    def test_chip_counts_are_capped_and_remainder_is_kept(self):
        """表示上限で落とした分は「ほか」で存在だけ残す（件数は出さない）。"""
        assert re.search(r"var OVERLAP_CHIP_MAX = 3;", self.src)
        assert re.search(r"var FACET_CHIP_MAX = 2;", self.src)
        body = _extract_function(self.src, "relationChipsHtml")
        assert "OVERLAP_CHIP_MAX" in body
        assert "FACET_CHIP_MAX" in body
        assert "CHIP_MORE_LABEL" in body
        assert "ほか" in self.src

    def test_chips_are_optional(self):
        body = _extract_function(self.src, "relationChipsHtml")
        assert "(candidate && candidate.overlap_components) || []" in body
        assert "(candidate && candidate.new_facets) || []" in body
        assert 'if (!overlaps.length && !facets.length) return "";' in body

    def test_unmeasured_fact_is_gated_by_relation_context(self):
        """下地ごと無いときは注記を出さない（全候補に同じ行を並べない）。"""
        body = _extract_function(self.src, "relationUnmeasuredHtml")
        assert "state.relationContext" in body
        assert "context.available" in body
        assert '!context.available) return "";' in body
        # 着地が測れた候補には出さない（重複した注記を並べない）。
        assert "candidate.landing" in body
        assert (
            "着地・重なりの近さは測定できませんでした（このまま取り込みできます）"
            in self.src
        )

    def test_relation_context_comes_from_the_search_response(self):
        body = _extract_function(self.src, "runSearch")
        assert "data.relation_context" in body
        opened = _extract_function(self.src, "openModal")
        assert "state.relationContext = null;" in opened

    def test_card_renders_landing_then_chips(self):
        body = _extract_function(self.src, "candidateCardHtml")
        assert "landingLineHtml(candidate)" in body
        assert "relationUnmeasuredHtml(candidate)" in body
        assert "relationChipsHtml(candidate)" in body
        assert body.index("landingLineHtml") < body.index("relationChipsHtml")

    def test_relation_text_is_escaped(self):
        for name in (
            "relationChipHtml",
            "landingLineHtml",
            "relationUnmeasuredHtml",
            "relationChipsHtml",
            "relationLegendHtml",
        ):
            body = _extract_function(self.src, name)
            assert "esc(" in body, f"{name} が esc() を通していない"

    def test_no_client_side_relation_scoring(self):
        """近さはサーバが決める。クライアントで計算・描画しない（PR2 / VA2）。"""
        for banned in (
            "Math.sqrt",
            "cosine",
            "similarity",
            "dot_product",
            "overlap_score",
            "重なり度",
            "スコア",
        ):
            assert banned not in self.code, f"数値算出の痕跡: {banned}"


# ---------------------------------------------------------------------------
# ⑦ PR3: 取り込みは既存の弁のみ
# ---------------------------------------------------------------------------


class TestIngestReusesExistingValve:
    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_boundary_constants_match_discovery(self):
        assert re.search(r"var SYNC_INGEST_MAX = 5;", self.src)
        assert re.search(r"var BATCH_INGEST_MAX = 50;", self.src)

    def test_boundary_predicate_is_strictly_greater_than_five(self):
        body = _extract_function(self.src, "usesBatchIngest")
        assert "count > SYNC_INGEST_MAX" in body

    def test_run_ingest_selects_existing_endpoints_only(self):
        body = _extract_function(self.src, "runIngest")
        assert '"/admin/discovery/ingest-batch"' in body
        assert '"/admin/discovery/ingest"' in body
        # レーダー専用の取り込みエンドポイントを作らない（PR3）。
        assert "/radar/ingest" not in self.src

    def test_ingest_notice_states_llm_usage_and_candidate_status(self):
        assert "解析には LLM を使用します" in self.src
        assert "解析パイプラインを実行します" in self.src
        assert "公開するまで学習者には表示されません" in self.src

    def test_ingest_button_disabled_without_selection(self):
        body = _extract_function(self.src, "renderIngestSummary")
        assert "button.disabled" in body
        assert "!ids.length" in body

    def test_domain_key_comes_from_the_seed(self):
        body = _extract_function(self.src, "runIngest")
        assert "payload.domain_key = seedDomainKey()" in body

    def test_accepted_items_go_to_injected_handler(self):
        body = _extract_function(self.src, "handleIngestResult")
        assert "deps.onUploadAccepted(" in body

    def test_queue_result_does_not_fake_ingested_status(self):
        body = _extract_function(self.src, "handleBatchResult")
        assert 'status = "ingested"' not in body

    def test_reuses_existing_upload_options(self):
        body = _extract_function(self.src, "uploadOptions")
        assert "upload-analyze-images" in body
        assert "getUploadModels" in body


# ---------------------------------------------------------------------------
# ⑧ 許可ドメイン未設定時の案内（UF1 継承の補助表示）
# ---------------------------------------------------------------------------


class TestAllowedDomainNotice:
    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_blocked_notice_text_matches_discovery(self):
        assert (
            "取得先ドメインが許可されていません。システム管理者が「AIモデル」タブで設定できます。"
            in self.src
        )

    def test_checks_existing_allowlist_endpoint(self):
        body = _extract_function(self.src, "checkAllowedDomains")
        assert '"/admin/url-fetch-domains"' in body
        assert "arxiv.org" in body

    def test_blocked_state_disables_ingest_button(self):
        body = _extract_function(self.src, "renderIngestSummary")
        assert "state.domainAllowed === false" in body
        assert "DOMAIN_BLOCKED_NOTICE" in body

    def test_unknown_state_is_stated_not_silently_allowed(self):
        body = _extract_function(self.src, "renderIngestSummary")
        assert "DOMAIN_UNKNOWN_NOTICE" in body
        assert "許可ドメインを確認できませんでした" in self.src


# ---------------------------------------------------------------------------
# ⑨ PR5: 明示操作のみ（ポーリング・自動検索なし）
# ---------------------------------------------------------------------------


class TestNoPushing:
    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_no_polling_or_timers(self):
        assert "setInterval" not in self.src
        assert "setTimeout" not in self.src

    def test_open_modal_does_not_search_or_compare(self):
        body = _extract_function(self.src, "openModal")
        assert "loadSeed();" in body
        assert "checkAllowedDomains();" in body
        assert "runSearch()" not in body
        assert "runCompare()" not in body

    def test_distance_change_does_not_trigger_search(self):
        body = _extract_function(self.src, "bindDistanceChoices")
        assert "state.distance = this.value" in body
        assert "runSearch" not in body

    def test_admin_js_opens_modal_only_from_the_row_button(self):
        src = _read(ADMIN_JS)
        assert src.count("PaperRadar.openModal(") == 1


# ---------------------------------------------------------------------------
# ⑩ PR7: 閉世界の正直さ
# ---------------------------------------------------------------------------


class TestClosedWorldHonesty:
    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_query_note_container_exists(self):
        assert 'id="pr-query-note"' in self.src

    def test_query_note_renders_query_and_closed_world_note(self):
        body = _extract_function(self.src, "renderQueryNote")
        assert "state.query" in body
        assert "state.closedWorldNote" in body
        assert "検索条件" in body

    def test_search_stores_closed_world_note_from_response(self):
        body = _extract_function(self.src, "runSearch")
        assert "closed_world_note" in body
        assert "data.query" in body

    def test_query_note_is_rendered_on_open_and_after_search(self):
        assert "renderQueryNote();" in _extract_function(self.src, "openModal")
        assert "renderQueryNote();" in _extract_function(self.src, "runSearch")

    def test_empty_result_is_not_called_absence_of_papers(self):
        assert "この検索条件では候補が見つかりませんでした。" in self.src
        assert "条件を変えると別の論文が見つかることがあります。" in self.src
        for banned in ("近い論文はありません", "該当する論文はありません", "類似論文はありません"):
            assert banned not in self.src, f"閉世界を外れた断定文: {banned}"

    def test_ingested_judgement_scope_is_stated(self):
        assert "URL経由で取り込まれた論文のみ判定できます" in self.src

    def test_subscription_is_not_written_from_this_screen(self):
        """PR1: この画面から分野購読を書き換えない（保存ボタンを置かない）。"""
        code = _strip_comments(self.src)
        assert "/admin/discovery/subscriptions" not in code
        assert '"PUT"' not in code
        assert "この画面から分野購読の条件は変更されません。" in self.src

    def test_dismissals_are_not_touched(self):
        """見送りは分野購読の概念。レーダーからは書かない・読まない（§5.1）。"""
        code = _strip_comments(self.src)
        assert "/admin/discovery/dismiss" not in code
        assert "/admin/discovery/restore" not in code


# ---------------------------------------------------------------------------
# ⑪ 候補一覧の状態別表示
# ---------------------------------------------------------------------------


class TestCandidateStates:
    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_ingested_is_labelled_and_selectable_only_for_compare(self):
        """取り込み済みは取り込みの対象にしない。比較の対象にだけ選べる（§24 C・IK-0759）。"""
        body = _extract_function(self.src, "candidateCardHtml")
        assert "INGESTED_BADGE_LABEL" in body
        assert 'status === "new"' in body
        assert "pr-select-compare-only" in body

    def test_ingested_badge_sits_on_the_title_row(self):
        """取り込み済みは一覧を流し読みしても分かる位置（タイトル行）に出す。

        灰色の小さな行だけに書いていると、候補一覧をざっと見たときに新着と見分けが
        つかない（教員は「取り込んだはずの論文がまた出てきた」と読む）。
        """
        body = _extract_function(self.src, "candidateCardHtml")
        title_row, _, rest = body.partition("INGESTED_BADGE_LABEL")
        # タイトルの描画とバッジの間に、他の行（帯ラベル・メタ情報）が挟まらない。
        assert "candidate.title" in title_row
        assert "distance_label" not in title_row
        assert "pr-ingested-badge" in title_row
        assert rest  # バッジの後にも本文が続く（カードを打ち切っていない）

    def test_ingested_rows_keep_the_arxiv_link(self):
        """取り込み済みでも元論文は開ける（確認の導線を塞がない）。"""
        body = _extract_function(self.src, "candidateCardHtml")
        after_status = body.split("INGESTED_STATUS_LINE", 1)[1]
        assert "abs_url" in after_status
        assert "arXiv で開く" in after_status

    def test_summary_is_collapsible(self):
        body = _extract_function(self.src, "candidateCardHtml")
        assert "<details" in body
        assert "要旨" in body

    def test_matched_keyphrases_are_shown_as_names_only(self):
        body = _extract_function(self.src, "candidateCardHtml")
        assert "matched_keyphrases" in body
        assert "一致: " in body

    def test_keyphrase_chips_keep_disabled_entries(self):
        body = _extract_function(self.src, "renderKeyphraseChips")
        assert "enabled = !" in body
        assert "splice" not in body, "キーフレーズは削除せず enabled で保持する（PD3/P4）"

    def test_keyphrase_section_is_hidden_outside_near(self):
        body = _extract_function(self.src, "renderKeyphraseSection")
        assert 'state.distance === "near"' in body

    def test_search_sends_keyphrases_only_for_near(self):
        body = _extract_function(self.src, "runSearch")
        assert 'state.distance === "near" ? enabledKeyphrases() : []' in body


# ---------------------------------------------------------------------------
# ⑫ arXiv 出所の後付け登録（3段階: 推定表示 / 自動登録 / 明示確認）
# ---------------------------------------------------------------------------


class TestArxivProvenanceRegistration:
    def setup_method(self):
        self.src = _read(RADAR_JS)
        self.code = _strip_comments(self.src)

    def test_seed_provenance_is_kept_in_state(self):
        assert "provenance: null," in self.code
        assert "provenanceAutoAttempted: false," in self.code
        body = _extract_function(self.src, "applySeed")
        assert "state.provenance = (seed && seed.provenance) || null;" in body

    def test_open_modal_resets_provenance_state(self):
        body = _extract_function(self.src, "openModal")
        assert "state.provenance = null;" in body
        assert "state.provenanceAutoAttempted = false;" in body

    def test_inferred_category_source_is_labelled_as_estimate(self):
        """推定プリフィルを「arXiv 由来として登録済み」に見せない。"""
        assert "arxiv_inferred:" in self.code
        assert (
            "ファイル名から推定した arXiv 情報です（教材の出所としては未登録）。"
            in self.src
        )

    def test_inferred_facts_are_stated(self):
        assert "ファイル名から arXiv-" in self.src
        assert " と推定し、タイトルが一致しました。" in self.src
        assert " と推定しましたが、arXiv から論文情報を取得できませんでした。" in self.src

    def test_auto_registration_is_attempted_only_once(self):
        body = _extract_function(self.src, "maybeAutoRegisterProvenance")
        assert "if (state.provenanceAutoAttempted) return;" in body
        assert "state.provenanceAutoAttempted = true;" in body
        # 一致していない推定を黙って登録しない。
        assert "prov.title_match" in body
        assert "prov.fetched" in body
        assert 'prov.status !== "inferred"' in body

    def test_auto_registration_runs_from_render_seed(self):
        body = _extract_function(self.src, "renderSeed")
        assert "maybeAutoRegisterProvenance();" in body
        assert "bindProvenanceActions(node);" in body

    def test_cannot_register_hides_the_control(self):
        """can_register === false のときだけ導線を隠す（未定義なら出す）。"""
        body = _extract_function(self.src, "provenanceHtml")
        assert "prov.can_register !== false" in body
        gate = _extract_function(self.src, "maybeAutoRegisterProvenance")
        assert "prov.can_register === false" in gate

    def test_mismatch_shows_both_titles_escaped(self):
        body = _extract_function(self.src, "provenanceHtml")
        assert "prov.arxiv_title" in body
        assert "prov.document_title" in body
        assert "esc(PROV_ARXIV_TITLE_HEAD" in body
        assert "esc(PROV_DOCUMENT_TITLE_HEAD" in body
        assert "arXiv の論文: " in self.src
        assert "この教材のタイトル: " in self.src

    def test_mismatch_requires_explicit_confirmation(self):
        body = _extract_function(self.src, "bindProvenanceActions")
        assert "window.confirm(" in body
        assert "PROV_ARXIV_TITLE_HEAD" in body
        assert "PROV_DOCUMENT_TITLE_HEAD" in body
        assert "registerProvenance(true);" in body

    def test_register_button_carries_anchor_and_label(self):
        assert 'id="pr-provenance-register"' in self.src
        assert 'data-ui-anchor="materials.radar-provenance"' in self.src
        assert "この論文として登録する" in self.src

    def test_register_posts_confirm_flag_to_the_provenance_endpoint(self):
        body = _extract_function(self.src, "registerProvenance")
        assert '"/admin/discovery/radar/provenance"' in body
        assert 'method: "POST"' in body
        assert "document_ref: documentId" in body
        assert "arxiv_id: prov.arxiv_id" in body
        assert "confirm: !!confirmed" in body

    def test_register_applies_returned_provenance_without_reverting_edits(self):
        # 登録成功は出所表示（provenance / categories_source）だけを更新する。
        # applySeed で seed 全体を差し替えると、POST の往復中に教員が編集した
        # 条件チップ（カテゴリ・キーフレーズ）が巻き戻るため禁止。
        body = _extract_function(self.src, "registerProvenance")
        assert "applySeed(" not in body
        assert "state.provenance = data.seed.provenance" in body
        assert "state.categoriesSource = data.seed.categories_source" in body
        assert "この教材の出所として登録しました。" in self.src

    def test_search_response_does_not_degrade_provenance(self):
        # 検索経路の seed は arXiv 再取得を省くため provenance が fetched=false に
        # 劣化しうる。手元の情報が減る方向の上書きをしないこと。
        body = _extract_function(self.src, "applySeedMeta")
        assert 'incoming.status === "registered" || !state.provenance' in body

    def test_register_failure_shows_server_detail_without_blocking_search(self):
        body = _extract_function(self.src, "registerProvenance")
        assert "detailText(err," in body
        # 失敗時に検索・比較を止めない（notice を出すだけ）。
        assert "state.searching" not in body
        assert "disabled" not in body

    def test_register_result_is_scoped_to_the_opened_document(self):
        body = _extract_function(self.src, "registerProvenance")
        assert "if (state.documentId !== documentId) return;" in body


# ---------------------------------------------------------------------------
# ⑬ キャッシュバスター（配信更新の取りこぼし防止）
# ---------------------------------------------------------------------------


class TestCacheBuster:
    def test_admin_html_bumps_the_radar_cache_buster(self):
        src = _read(ADMIN_HTML)
        assert "js/admin-paper-radar.js?v=paper-radar-20261211-1" in src


# ---------------------------------------------------------------------------
# ⑮ 取得する形式（TeX ソース / PDF）
# ---------------------------------------------------------------------------


class TestSourceFormatSwitch:
    """既定は TeX ソース。形式はサーバの語彙をそのまま送る。

    ここを落とすと「TeX を選んだのに PDF が取り込まれた（あるいはその逆）」が
    起こり、しかも画面上は区別が付かない（解析結果を開くまで分からない）。
    """

    def setup_method(self):
        self.src = _read(RADAR_JS)
        self.code = _strip_comments(self.src)

    def test_switch_exists_with_both_formats(self):
        body = _extract_function(self.src, "formatRadiosHtml")
        assert "FORMAT_OPTIONS" in body
        assert 'name="pr-format-choice"' in body
        assert "FORMAT_OPTIONS = [" in self.src
        assert '{ value: "tex", label: "TeX ソース" }' in self.src
        assert '{ value: "pdf", label: "PDF" }' in self.src

    def test_html_is_not_offered(self):
        # arXiv の Access Paper には HTML もあるが、解析パイプラインの入力ではない。
        options = self.src.split("FORMAT_OPTIONS = [", 1)[1].split("]", 1)[0]
        assert "html" not in options.lower()

    def test_default_is_tex(self):
        assert 'DEFAULT_SOURCE_FORMAT = "tex"' in self.code
        assert "sourceFormat: DEFAULT_SOURCE_FORMAT" in self.code

    def test_opening_the_modal_resets_the_format(self):
        body = _extract_function(self.src, "openModal")
        assert "state.sourceFormat = DEFAULT_SOURCE_FORMAT" in body

    def test_format_is_sent_with_the_ingest_request(self):
        body = _extract_function(self.src, "runIngest")
        assert "payload.source_format = state.sourceFormat" in body

    def test_changing_the_format_does_not_search(self):
        body = _extract_function(self.src, "bindFormatChoices")
        assert "state.sourceFormat = this.value" in body
        assert "runSearch" not in body

    def test_switch_carries_the_anchor_and_sits_with_the_ingest_controls(self):
        body = _extract_function(self.src, "modalHtml")
        assert 'data-ui-anchor="materials.radar-format"' in body
        format_block, _, rest = body.partition('id="pr-format"')
        # 取り込みの区画（フッター）にあり、検索条件の区画より後ろにある。
        assert 'id="pr-search-btn"' in format_block
        assert 'id="pr-ingest-btn"' in rest

    def test_fallback_to_pdf_is_stated_before_choosing(self):
        # PD6: TeX を投稿していない論文があることを、選ぶ前に事実として言っておく。
        assert "FORMAT_NOTICE" in _extract_function(self.src, "modalHtml")
        notice = self.src.split("FORMAT_NOTICE =", 1)[1].split(";", 1)[0]
        assert "TeX" in notice and "PDF" in notice

    def test_no_client_side_url_building(self):
        # 取得先 URL の組み立てはサーバ（core/paper_discovery/schema.py）の責務。
        assert "arxiv.org/src" not in self.code
        assert "arxiv.org/pdf" not in self.code


# ---------------------------------------------------------------------------
# ⑭ arXiv 側のアクセス制限（HTTP 429）の表示
# ---------------------------------------------------------------------------


class TestArxivBlockedBanner:
    """§14.8: 「制限されている」ことを画面の一等地で言う。

    ここを落とすと、arXiv がこの環境からの問い合わせを止めている回に画面へ残るのは
    灰色の事実行と「候補が見つかりませんでした」だけになり、**向こうが止めている**
    ことが「近い論文が無い」と読めてしまう（§13.1 と同じ誤読の、別の入口）。
    """

    def setup_method(self):
        self.src = _read(RADAR_JS)
        self.code = _strip_comments(self.src)

    def test_banner_element_exists_in_the_conditions_block(self):
        body = _extract_function(self.src, "modalHtml")
        assert 'id="pr-arxiv-blocked"' in body
        # 距離ラジオより前（条件欄の先頭）に置く。
        assert body.index('id="pr-arxiv-blocked"') < body.index('id="pr-distance"')

    def test_banner_is_hidden_until_the_server_says_so(self):
        body = _extract_function(self.src, "modalHtml")
        assert "display:none" in body.split('id="pr-arxiv-blocked"')[1][:400]
        render = _extract_function(self.src, "renderArxivBlocked")
        assert "if (!state.arxivBlocked)" in render
        assert 'node.style.display = "none";' in render

    def test_banner_is_visually_distinct_from_grey_fact_lines(self):
        """灰色の事実行に紛れさせない（枠 + 注意色 + 地色）。"""
        body = _extract_function(self.src, "modalHtml")
        block = body.split('id="pr-arxiv-blocked"')[1][:400]
        assert "border:1px solid var(--color-text-danger" in block
        assert "background:" in block

    def test_static_headings_are_fixed_and_carry_no_numbers(self):
        for head in ("arXiv からのアクセス制限中", "arXiv に問い合わせできませんでした"):
            assert head in self.src, f"見出しが無い: {head}"
            assert not re.search(r"\d", head), f"見出しに数字がある: {head}"

    def test_blocked_and_unreachable_headings_are_distinct(self):
        render = _extract_function(self.src, "renderArxivBlocked")
        assert "ARXIV_UNREACHABLE_HEAD" in render
        assert "ARXIV_BLOCKED_HEAD" in render
        assert '=== "unreachable"' in render

    def test_body_text_comes_from_the_server_only(self):
        """理由の本文はサーバの事実文だけ（フロントで言い換えない）。"""
        render = _extract_function(self.src, "renderArxivBlocked")
        assert "state.arxivBlockedNote" in render
        picker = _extract_function(self.src, "blockedNoteFrom")
        assert "data.seed.arxiv_blocked_note" in picker
        assert "data.note" in picker
        # 待ち時間・回数・再試行の案内をフロントが発明しない。
        for invented in ("分後", "秒後", "回まで", "しばらくすると復旧", "自動的に再試行"):
            assert invented not in self.code, f"縮退理由の文言を持っている: {invented}"

    def test_seed_flag_is_applied_when_the_seed_loads(self):
        body = _extract_function(self.src, "applySeed")
        assert "seed.arxiv_blocked" in body
        assert "applyArxivBlocked(" in body

    def test_search_and_compare_responses_apply_the_flag(self):
        for name in ("runSearch", "applyCompareResult"):
            body = _extract_function(self.src, name)
            assert "arxiv_blocked" in body, f"{name} が arxiv_blocked を読んでいない"

    def test_only_an_explicit_false_clears_the_flag(self):
        """キーの無いレスポンスで黙って通常表示へ戻さない（減る方向の上書き禁止）。"""
        body = _extract_function(self.src, "applyArxivBlocked")
        assert "flag === true" in body
        assert "flag === false" in body
        assert "state.arxivBlocked = false;" in body
        # else（キーなし）で解除する分岐を作らない。
        assert "} else {" not in body

    def test_bad_gateway_is_detected_by_status_not_by_japanese_text(self):
        body = _extract_function(self.src, "applyRequestFailure")
        assert "err.http_status !== 502" in body
        assert '"unreachable"' in body
        reject = _extract_function(self.src, "rejectWithBody")
        assert "payload.http_status = res.status;" in reject

    def test_provenance_registration_keeps_seed_note_and_blocked_marker(self):
        # registerProvenance も applySeedMeta と同じ規律: 記帳後の seed で
        # 手元の note を消さず、arxiv_blocked は明示値だけを受ける。
        body = _extract_function(self.src, "registerProvenance")
        assert "var previousNote = state.seed && state.seed.note;" in body
        assert "if (!data.seed.note && previousNote) state.seed.note = previousNote;" in body
        assert "applyArxivBlocked(" in body

    def test_search_failure_routes_through_it_but_compare_does_not(self):
        # 検索の 502 は arXiv 到達失敗だけなのでバナーに拾う。
        body = _extract_function(self.src, "runSearch")
        assert "applyRequestFailure(err);" in body, "runSearch で 502 を拾っていない"
        # 比較の 502 は LLM 失敗（_DETAIL_COMPARE_UNAVAILABLE）でも返るため、
        # 「arXiv に問い合わせできませんでした」の見出しを付けない（原因の取り違え防止）。
        compare = _extract_function(self.src, "runCompare")
        assert "applyRequestFailure(err);" not in compare
        assert "applyArxivBlocked(true" not in compare

    def test_empty_result_line_is_suppressed_while_blocked(self):
        body = _extract_function(self.src, "renderCandidates")
        assert "state.arxivBlocked" in body
        blocked_at = body.index("state.arxivBlocked")
        empty_at = body.index("EMPTY_RESULT_NOTICE")
        assert blocked_at < empty_at, "ブロック判定が空一覧の文言より後になっている"
        assert "state.arxivBlockedNote" in body

    def test_search_button_stays_enabled_and_the_hint_changes(self):
        """制限中もボタンは押せる（サーバは 200 の事実文を返すだけ・費用ゼロ）。"""
        assert "制限中は arXiv へ問い合わせません。" in self.src
        hint = _extract_function(self.src, "renderSearchHint")
        assert "state.arxivBlocked" in hint
        assert "ARXIV_BLOCKED_SEARCH_HINT" in hint
        # ボタンを無効化しない。
        run = _extract_function(self.src, "runSearch")
        assert "state.arxivBlocked" not in run.split("api(")[0]

    def test_no_countdown_or_auto_retry(self):
        for banned in ("setTimeout", "setInterval", "retryAfter", "retry_after"):
            assert banned not in self.code, f"自動再試行・カウントダウンの痕跡: {banned}"


class TestRadarIngestDomain:
    """レーダーの取り込み「解析の分野」（2026-10-16・paper_radar_design.md §16）。"""

    def test_row_and_anchor(self):
        src = _read(RADAR_JS)
        assert 'id="pr-ingest-domain-row" data-ui-anchor="materials.radar-ingest-domain"' in src

    def test_default_is_seed_material_domain(self):
        src = _read(RADAR_JS)
        assert "state.seedCartridgeId = (options && options.cartridgeId)" in src
        assert "loadIngestDomainOptions(state.seedCartridgeId);" in src

    def test_domain_key_stays_audit_only(self):
        src = _read(RADAR_JS)
        assert "payload.cartridge_id = selectedIngestDomain();" in src
        assert "payload.domain_key = seedDomainKey();" in src


# ---------------------------------------------------------------------------
# キーフレーズの供給（設計書 §16 — 承認前の教材でも出所と縮退を正直に言う）
# ---------------------------------------------------------------------------

DISCOVERY_JS = FRONTEND_DIR / "js" / "admin-paper-discovery.js"


def _js_source_labels(src: str) -> dict:
    block = src.split("var SOURCE_LABELS = {", 1)[1].split("};", 1)[0]
    return dict(re.findall(r'(\w+):\s*"([^"]*)"', block))


class TestKeyphraseSupply:
    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_source_labels_mirror_label_vocab(self):
        """両モジュールの SOURCE_LABELS は label_vocab の逐語ミラー。"""
        import sys

        backend = str(ROOT / "backend")
        if backend not in sys.path:
            sys.path.insert(0, backend)
        from core.label_vocab import KEYPHRASE_SOURCE_LABELS
        from core.paper_discovery.schema import KEYPHRASE_SOURCES

        assert set(KEYPHRASE_SOURCE_LABELS) == set(KEYPHRASE_SOURCES)
        for path in (RADAR_JS, DISCOVERY_JS):
            assert _js_source_labels(_read(path)) == dict(KEYPHRASE_SOURCE_LABELS), path.name

    def test_supply_note_container_and_render(self):
        assert 'id="pr-keyphrase-supply-note"' in self.src
        body = _extract_function(self.src, "renderKeyphraseSupplyNote")
        assert "state.keyphraseSupplyNote" in body
        # 文言はサーバの素通し（クライアントで作らない）。
        assert "textContent" in body
        assert "innerHTML" not in body

    def test_seed_supply_note_is_read_from_the_server(self):
        body = _extract_function(self.src, "applySeed")
        assert "keyphrase_supply" in body

    def test_chips_render_the_supply_note(self):
        body = _extract_function(self.src, "renderKeyphraseChips")
        assert "renderKeyphraseSupplyNote()" in body

    def test_search_without_keyphrases_note_is_shown(self):
        assert "keyphrase_note" in _extract_function(self.src, "runSearch")
        assert "state.keyphraseNote" in _extract_function(self.src, "renderQueryNote")

    def test_no_new_anchor_for_fact_lines(self):
        """事実表示なので data-ui-anchor を付けない（admin-indicators.js と同じ規律）。"""
        idx = self.src.index('id="pr-keyphrase-supply-note"')
        line = self.src[self.src.rfind("\n", 0, idx): self.src.find("\n", idx)]
        assert "data-ui-anchor" not in line


# ---------------------------------------------------------------------------
# ⑲ 第 2 波 — 縮退の事実文・カテゴリの既定・取り込み済みの導線・関係の種類・題名
#    （paper_radar_design.md §19）
# ---------------------------------------------------------------------------


class TestRadarWave2:
    src = _read(RADAR_JS)
    admin = _read(ADMIN_JS)

    def test_facts_are_rendered_from_the_server(self):
        body = _extract_function(self.src, "renderFacts")
        assert "state.facts" in body
        assert 'el("pr-facts")' in body
        run = _extract_function(self.src, "runSearch")
        assert "state.facts = (data && data.facts) || [];" in run
        assert 'id="pr-facts"' in self.src

    def test_only_enabled_categories_are_sent(self):
        run = _extract_function(self.src, "runSearch")
        assert "categories: enabledCategories()," in run
        chips = _extract_function(self.src, "categoryChipsFromSeed")
        assert "seed.category_candidates" in chips
        assert "entry.enabled !== false" in chips

    def test_category_chips_toggle_with_strike_through(self):
        body = _extract_function(self.src, "renderCategoryChips")
        assert "chipStyle(chip.enabled)" in body
        assert ".pr-category-chip" in body

    def test_ingested_actions_carry_the_four_anchors(self):
        body = _extract_function(self.src, "ingestedActionsHtml")
        for anchor in (
            "materials.radar-ingested-open-material",
            "materials.radar-ingested-graph-review",
            "materials.radar-ingested-landscape",
            "materials.radar-chain-seed",
        ):
            assert anchor in body

    def test_not_ready_buttons_are_disabled_with_a_reason(self):
        body = _extract_function(self.src, "ingestedActionButtonHtml")
        assert "disabled title=" in body
        actions = _extract_function(self.src, "ingestedActionsHtml")
        assert "material.status === ANALYSIS_COMPLETED" in actions

    def test_chain_reopens_the_modal_with_the_new_seed(self):
        body = _extract_function(self.src, "bindIngestedActions")
        assert "openModal(" in body
        assert 'button.getAttribute("data-document-id")' in body
        assert "cartridgeId:" in body

    def test_accepted_items_remember_the_material(self):
        body = _extract_function(self.src, "handleIngestResult")
        assert "state.acceptedById[arxivId]" in body
        assert "item.material_id" in body

    def test_materials_reload_notifies_the_radar_without_polling(self):
        render = _extract_function(self.admin, "renderMaterials")
        assert "window.PaperRadar.onMaterialsUpdated" in render
        hook = _extract_function(self.src, "onMaterialsUpdated")
        assert "api(" not in hook
        assert "setInterval" not in self.src

    def test_admin_injects_the_navigation_deps(self):
        for key in (
            "getMaterial: findMaterialInList",
            "focusMaterialRow: focusMaterialRow",
            "openGraphReview:",
            "openLandscape: openLandscapeModal",
        ):
            assert key in self.admin

    def test_compare_relation_label_is_passed_through(self):
        body = _extract_function(self.src, "compareBlockHtml")
        assert "item.relation_label" in body
        assert "RELATION_NONE_KIND" in body
        assert 'RELATION_NONE_KIND = "no_notable_common_ground"' in self.src

    def test_seed_header_prefers_the_display_title(self):
        body = _extract_function(self.src, "renderSeed")
        assert "seed.display_title || seed.title" in body
        assert "seed.title_note" in body
        meta = _extract_function(self.src, "applySeedMeta")
        assert "previous.display_title" in meta


# ---------------------------------------------------------------------------
# 第 3 波（設計書 §20）: 当たらなかった語・網を広げている語・帯と関係の読み方
# ---------------------------------------------------------------------------


class TestRadarWave3:
    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_search_reads_hits_and_notes(self):
        body = _extract_function(self.src, "runSearch")
        for key in ("keyphrase_hits", "keyphrase_hits_note", "keyphrase_widening_note",
                    "reading_note"):
            assert key in body
        # 当たり外れのチップの印を検索のたびに描き直す。
        assert "renderKeyphraseChips()" in body

    def test_hits_note_container_is_a_fact_line_without_anchor(self):
        assert 'id="pr-keyphrase-hits-note"' in self.src
        idx = self.src.index('id="pr-keyphrase-hits-note"')
        assert "data-ui-anchor" not in self.src[idx - 200: idx + 200]
        body = _extract_function(self.src, "renderKeyphraseHitsNote")
        assert "state.keyphraseHitsNote" in body and "state.keyphraseWideningNote" in body
        assert "renderKeyphraseHitsNote()" in _extract_function(self.src, "renderKeyphraseChips")

    def test_missed_chip_gets_a_mark_not_a_strikethrough(self):
        """当たらなかった語は「外した」とは別の印（打ち消し表示にしない）。"""
        body = _extract_function(self.src, "renderKeyphraseChips")
        assert "KEYPHRASE_MISS_MARK" in body
        assert "hitInfo.hit === false" in body
        # 打ち消しは enabled だけで決まる（当たり外れで chipStyle を変えない）。
        assert "chipStyle(entry.enabled)" in body

    def test_client_does_not_build_hit_sentences(self):
        """事実文はサーバの素通し（クライアントで「当たらなかった語:」を組み立てない）。"""
        assert "当たらなかった語: " not in self.src
        assert "網を広げて" not in self.src

    def test_reading_note_only_with_relation_labels(self):
        body = _extract_function(self.src, "renderFacts")
        assert "state.readingNote && hasRelationLabels()" in body
        assert "relation_label" in _extract_function(self.src, "hasRelationLabels")
        assert "renderFacts()" in _extract_function(self.src, "applyCompareResult")
        # 文言はサーバ（radar.READING_NOTE_*）が持つ。
        assert "要旨どうしの近さ" not in self.src

    def test_hits_are_reset_on_open(self):
        body = _extract_function(self.src, "openModal")
        for key in ("state.keyphraseHits = {}", 'state.keyphraseHitsNote = ""',
                    'state.keyphraseWideningNote = ""', 'state.readingNote = ""'):
            assert key in body

    def test_hits_carry_no_counts(self):
        """PD4: 当たった件数を読まない・描かない（真偽だけ）。"""
        body = _extract_function(self.src, "runSearch")
        assert "hit.count" not in body and "hit_count" not in self.src


class TestRadarWave4:
    """§21 B / C / D — 取り込み済みカードの配置の対比・構造照合の成立条件・前の起点。"""

    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_contrast_three_lines_are_drawn_on_ingested_cards(self):
        body = _extract_function(self.src, "placementContrastHtml")
        for key in ("placement_contrast", "shared", "seed_only", "candidate_only",
                    "placement_contrast_note", "module_match_note"):
            assert key in body
        assert "item.provenance_label" in _extract_function(self.src, "contrastItemText")
        assert "placementContrastHtml(candidate)" in self.src

    def test_contrast_does_not_draw_numbers(self):
        body = _extract_function(self.src, "placementContrastHtml")
        for word in ("weight", "confidence", ".length +", "toFixed"):
            assert word not in body

    def test_previous_seed_is_drawn_from_the_in_memory_history_only(self):
        assert "previousSeedTitle" in _extract_function(self.src, "openModal")
        assert 'id="pr-seed-previous"' in _extract_function(self.src, "renderSeed")
        chain = _extract_function(self.src, "bindIngestedActions")
        assert "previousSeedTitle" in chain
        # 保存しない（localStorage / API に送らない）。
        for line in self.src.splitlines():
            if "previousSeedTitle" in line:
                assert "localStorage" not in line and "fetch" not in line


class TestRadarWave5:
    """§22 C — 対比を観点ごと・領域と概念を分けて描く（観点の訳語は JS に持たない）。"""

    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_items_are_grouped_by_server_perspective_label(self):
        body = _extract_function(self.src, "contrastByPerspective")
        assert "item.perspective_label" in body

    def test_region_and_concept_are_drawn_apart(self):
        body = _extract_function(self.src, "contrastItemsText")
        assert 'item.layer === "region"' in body
        assert 'item.layer === "concept"' in body
        assert "CONTRAST_LAYER_REGION" in body and "CONTRAST_LAYER_CONCEPT" in body

    def test_no_perspective_vocabulary_table_in_js(self):
        for key in ("PERSPECTIVE_LABELS", "方法から", "観測から", "応用から"):
            assert key not in self.src


class TestSoleWideningChipMark:
    """§23.5: 網を広げる語のチップに印（当たらずと同じ添え方）・title はサーバ文言の素通し。"""

    def test_chip_marks_widening_word(self):
        src = _read(RADAR_JS)
        assert 'var KEYPHRASE_WIDENS_MARK = "網を広げる";' in src
        assert "hit.widens_note" in src
        assert "hitInfo.widensNote" in src
        assert "pr-keyphrase-widens" in src
        # 日本語の事実文はサーバが正本（JS に焼き込まない）。
        assert "この語だけに一致した候補が多く" not in src


class TestCompareCandidateAnalysisSource:
    """IK-0818 / §22.5: 取り込み済み候補の解析結果に由来する重なり・違いの出所を添える。"""

    def test_source_note_is_rendered_from_the_server(self):
        src = _read(RADAR_JS)
        body = _extract_function(src, "compareBlockHtml")
        assert "compareSourceNoteHtml(overlap.source_note)" in body
        assert "compareSourceNoteHtml(diff.source_note)" in body
        assert "item.analysis_note" in body
        assert "pr-compare-source-note" in src
        # 出所の日本語はサーバが正本（JS に焼き込まない）。
        assert "候補側の解析結果から" not in src
        assert "教員の承認前" not in src

    def test_no_new_anchor_for_the_source_note(self):
        src = _read(RADAR_JS)
        helper = _extract_function(src, "compareSourceNoteHtml")
        assert "data-ui-anchor" not in helper


class TestRadarWave24:
    """§24 — 網の偏り（A）・帯の母集団（B）・取り込み済みの比較（C）・起点の系譜（D）。"""

    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_dominant_note_is_a_server_pass_through(self):
        assert "keyphrase_dominant_note" in _extract_function(self.src, "runSearch")
        assert "state.keyphraseDominantNote" in _extract_function(self.src, "renderKeyphraseHitsNote")
        assert 'state.keyphraseDominantNote = ""' in _extract_function(self.src, "openModal")
        # 文言はサーバ（radar.NOTE_KEYPHRASE_DOMINANT_TEMPLATE）が持つ。
        assert "一般語に寄って" not in self.src

    def test_band_population_note_is_drawn_once_near_the_legend(self):
        assert "band_population_note" in _extract_function(self.src, "runSearch")
        body = _extract_function(self.src, "renderCandidates")
        legend = body.index("relationLegendHtml()")
        assert body.index("bandPopulationNoteHtml()") > legend
        assert body.count("bandPopulationNoteHtml()") == 1
        note = _extract_function(self.src, "bandPopulationNoteHtml")
        assert "state.bandPopulationNote" in note
        assert "available === false" in note
        assert 'id="pr-band-population-note"' in note
        assert "data-ui-anchor" not in note, "事実の段落はアンカーにしない"
        assert "取得していない論文" not in self.src, "文言はサーバの素通し"

    def test_ingested_candidates_are_selectable_for_compare_only(self):
        body = _extract_function(self.src, "candidateCardHtml")
        assert 'status === "ingested"' in body
        assert "pr-select-compare-only" in body
        assert "INGESTED_COMPARE_HINT" in body
        ingest_ids = _extract_function(self.src, "selectedIngestIds")
        assert 'candidate.status !== "new"' in ingest_ids
        assert "selectedIngestIds()" in _extract_function(self.src, "runIngest")
        assert "selectedIngestIds()" in _extract_function(self.src, "renderIngestSummary")
        # 比較は従来どおり選択した全件（取り込み済みを含む）。
        assert "selectedIds()" in _extract_function(self.src, "runCompare")

    def test_ingest_sends_the_seed_document(self):
        body = _extract_function(self.src, "runIngest")
        assert "payload.seed_document_id" in body
        for line in self.src.splitlines():
            if "seed_document_id" in line:
                assert "localStorage" not in line

    def test_lineage_is_drawn_from_the_server_line(self):
        assert "seed.lineage_line" in _extract_function(self.src, "applySeed")
        body = _extract_function(self.src, "renderSeed")
        assert 'id="pr-seed-lineage"' in body
        assert "state.lineageLine" in body and "state.lineageNote" in body
        # 系譜があるときは JS 内の 1 段だけの「前の起点」行に優先する。
        assert body.index("state.lineageLine") < body.index("state.previousSeedTitle")
        assert "この起点の系譜" not in self.src, "見出しの文言もサーバの素通し"
        open_body = _extract_function(self.src, "openModal")
        assert 'state.lineageLine = ""' in open_body and 'state.lineageNote = ""' in open_body


class TestRadarWave24WideningChip:
    """§24 A — 網を広げる語（dominant を含む）のチップに印と「外して探し直す」の案内。"""

    def setup_method(self):
        self.src = _read(RADAR_JS)

    def test_dominant_words_get_the_widening_mark_and_action_title(self):
        body = _extract_function(self.src, "renderKeyphraseChips")
        assert "hitInfo.dominant === true" in body
        assert "KEYPHRASE_WIDENS_ACTION_TITLE" in body
        assert "dominant_note" in _extract_function(self.src, "runSearch")

    def test_removal_stays_the_teachers_click(self):
        """外すのはチップのクリック（enabled の反転）だけで、自動で外さない・自動で検索しない。"""
        body = _extract_function(self.src, "renderKeyphraseChips")
        assert "runSearch" not in body
        assert ".enabled = !state.keyphrases[index].enabled" in body
        run = _extract_function(self.src, "runSearch")
        assert "enabled = false" not in run


class TestCandidateCardShowsArxivNumber:
    """候補カードの本文に arXiv の番号を出す（リンクの中だけだと人に伝えられない — IK-1403）。"""

    def test_card_meta_carries_arxiv_number(self):
        body = _extract_function(_strip_comments(_read(RADAR_JS)), "candidateCardHtml")
        assert 'meta.push("arXiv: " + arxivId)' in body
