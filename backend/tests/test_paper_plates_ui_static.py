"""論文の図解（PV層）の共有レンダラ・スライド再生・学習者の画面の静的ガードレール。

設計: ``docs/features/paper_visual_explainer_design.md``（PV3・PV5・PV8・PV9・§9.4・§10.2・§10.3）。

固定すること:

1. ``paper-plates.js`` は ES5（``const`` / ``let`` / アロー関数 / テンプレートリテラルが無い）。
2. ``innerHTML`` への代入は KaTeX の出力を入れる 1 箇所だけ（PV3: 仕様の文字列を innerHTML に入れない）。
3. 役割ラベルの表が ``core/label_vocab.py::PLATE_ROLE_LABELS`` の逐語ミラー。
4. 音声なしのタイマーの時間換算が ``app.js`` の ``simulatePlayback`` と同じ値。
5. 再生部品に残り時間・割合・視聴済みの表示が無い（PV9）。共有部品は取得をしない。
6. ``discuss.js`` は ``visual_plates`` が無い論文で区画を作らず、``<details>`` に ``open`` を付けない。
7. 音声の取得先は学習者の 2 経路だけ。
8. ``index.html`` の読み込み順（paper-plates.js → discuss.js）と CSS。
9. 6 型すべての描画関数が在る。
10. アンカー（``discuss.visual-plates`` / ``discuss.visual-plates-play``）の 3 点セット。
"""

from __future__ import annotations

import re
from pathlib import Path

from core import label_vocab
from core.help_kb.ui_anchors import KNOWN_UI_ANCHOR_IDS, UI_ANCHORS
from core.visual_explainer import schema as pv_schema

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "frontend" / "public" / "js"
PLATES_JS = JS_DIR / "paper-plates.js"
CHART_JS = JS_DIR / "paper-plates-chart.js"  # 量の模式図 12 種（設計書 §20 で核から分けた）
PLATES_CSS = ROOT / "frontend" / "public" / "css" / "paper-plates.css"
DISCUSS_JS = JS_DIR / "discuss.js"
APP_JS = JS_DIR / "app.js"
INDEX_HTML = ROOT / "frontend" / "public" / "index.html"
MANUAL = ROOT / "docs" / "manual" / "student" / "02-student.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(^|[^:\\\"'])//[^\n]*", r"\1", src)


def _function_block(src: str, name: str) -> str:
    start = src.index("function " + name + "(")
    depth = 0
    i = src.index("{", start)
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[start : j + 1]
    raise AssertionError("関数の終わりが見つからない: " + name)


# ---------------------------------------------------------------------------
# 1. ES5
# ---------------------------------------------------------------------------


class TestEs5:
    def test_no_es6_syntax(self):
        code = _strip_comments(_read(PLATES_JS))
        assert not re.search(r"\bconst\s", code), "const を使わない（ES5）"
        assert not re.search(r"\blet\s", code), "let を使わない（ES5）"
        assert "=>" not in code, "アロー関数を使わない（ES5）"
        assert "`" not in code, "テンプレートリテラルを使わない（ES5）"
        assert not re.search(r"\bclass\s+[A-Z]", code), "class 構文を使わない（ES5）"

    def test_iife_publishes_window_paper_plates(self):
        src = _read(PLATES_JS)
        assert "root.PaperPlates = {" in src
        assert "render: render" in src and "openPlayer: openPlayer" in src


# ---------------------------------------------------------------------------
# 2. innerHTML は KaTeX の出力だけ
# ---------------------------------------------------------------------------


class TestInnerHtml:
    def test_inner_html_assigned_only_with_katex_output(self):
        code = _strip_comments(_read(PLATES_JS))
        assignments = re.findall(r"\.innerHTML\s*=\s*([^;]+);", code)
        assert assignments == ["html"], assignments
        block = _function_block(code, "mathNode")
        assert ".innerHTML = html" in block
        assert "renderToString(" in block
        assert "throwOnError: false" in block and "trust: false" in block

    def test_no_insert_adjacent_html_or_document_write(self):
        code = _strip_comments(_read(PLATES_JS))
        assert "insertAdjacentHTML" not in code
        assert "outerHTML" not in code
        assert "document.write" not in code

    def test_katex_presence_is_checked_on_every_call(self):
        code = _strip_comments(_read(PLATES_JS))
        assert "function katexLib()" in code
        assert "katexLib()" in _function_block(code, "mathNode")


# ---------------------------------------------------------------------------
# 3. 役割ラベルのミラー
# ---------------------------------------------------------------------------


_ENTRY_RE = re.compile(r"\"([^\"]+)\"\s*:\s*\"([^\"]*)\"")


class TestRoleLabelMirror:
    def test_role_labels_match_label_vocab(self):
        src = _read(PLATES_JS)
        marker = "var ROLE_LABELS = {"
        start = src.index(marker)
        end = src.index("};", start)
        table = dict(_ENTRY_RE.findall(src[start + len(marker) : end]))
        assert table == dict(label_vocab.PLATE_ROLE_LABELS)

    def test_role_vocabulary_matches_schema(self):
        src = _read(PLATES_JS)
        m = re.search(r"var ROLES = \[([^\]]*)\]", src)
        assert m
        roles = tuple(re.findall(r"\"([^\"]+)\"", m.group(1)))
        assert roles == pv_schema.PLATE_ROLES

    def test_role_colors_are_variables_with_dark_values(self):
        css = _read(PLATES_CSS)
        for role in ("target", "nuisance", "observable"):
            assert css.count("--pp-" + role + ":") >= 2, role  # ライトとダークの両方
            assert "--pp-" + role + "-bg:" in css
        # 部品の規則（:root と dark の定義ブロックの外）に色のリテラルを直書きしない。
        rules = re.sub(r":root\s*\{[^}]*\}", "", css)
        rules = re.sub(r":root\[data-theme=\"dark\"\],\s*\.pp-theme-dark\s*\{[^}]*\}", "", rules)
        rules = re.sub(r"/\*.*?\*/", "", rules, flags=re.S)
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", rules), "色は変数で指定する"
        assert "rgba(" not in rules and "rgb(" not in rules


# ---------------------------------------------------------------------------
# 4. 時間換算は app.js の simulatePlayback と同じ値
# ---------------------------------------------------------------------------


class TestTimerParity:
    def test_timer_values_match_simulate_playback(self):
        app = _function_block(_read(APP_JS), "simulatePlayback")
        en = re.search(r"Math\.max\((\d+),\s*words\s*\*\s*(\d+)\)", app)
        ja = re.search(r"Math\.max\((\d+),\s*text\.length\s*\*\s*(\d+)\)", app)
        assert en and ja, "simulatePlayback の時間換算が見つからない"
        plates = _read(PLATES_JS)

        def const(name: str) -> int:
            m = re.search(r"var " + name + r" = (\d+);", plates)
            assert m, name
            return int(m.group(1))

        assert const("TIMER_MIN_MS") == int(ja.group(1)) == int(en.group(1))
        assert const("TIMER_MS_PER_CHAR") == int(ja.group(2))
        assert const("TIMER_MS_PER_WORD") == int(en.group(2))

    def test_fallback_uses_the_constants_in_the_same_shape(self):
        block = _function_block(_read(PLATES_JS), "fallbackMs")
        assert "Math.max(TIMER_MIN_MS, words * TIMER_MS_PER_WORD)" in block
        assert "Math.max(TIMER_MIN_MS, text.length * TIMER_MS_PER_CHAR)" in block
        assert 'language === "en"' in block


# ---------------------------------------------------------------------------
# 5. 押し付けない・取得しない
# ---------------------------------------------------------------------------


class TestNoPressure:
    def test_no_remaining_time_ratio_or_watched_marks(self):
        code = _strip_comments(_read(PLATES_JS))
        for word in ("残り", "視聴", "既読", "完了", "達成"):
            assert word not in code, word
        # 割合は進み具合のバーの幅にだけ使い、文字として出さない。
        # "%" の文字は進み具合のバーの幅と、絵の中のラベルの位置（cssPct）の 2 箇所だけ。
        assert re.findall(r"\"%\"", code) == ['"%"', '"%"']
        assert 'function cssPct(v) { return n1(v) + "%"; }' in code
        assert "fill.style.width" in code
        assert "currentTime" not in _function_block(code, "renderState")

    def test_player_does_not_autoplay_on_open(self):
        block = _function_block(_strip_comments(_read(PLATES_JS)), "openPlayer")
        tail = block[block.index("doc.body.appendChild(overlay)") :]
        assert "ctrl.play()" not in tail and "ctrl.toggle()" not in tail
        assert "ctrl.goTo(" in tail

    def test_audio_is_fetched_only_for_plates_with_audio(self):
        block = _function_block(_read(PLATES_JS), "openPlayer")
        assert "list[i].has_audio" in block

    def test_shared_part_does_not_fetch_or_store(self):
        code = _strip_comments(_read(PLATES_JS))
        for word in ("fetch(", "XMLHttpRequest", "localStorage", "sessionStorage", "/api/"):
            assert word not in code, word

    def test_no_audio_notice_text(self):
        assert "音声なし（字幕で進みます）" in _read(PLATES_JS)

    def test_no_fade_transition(self):
        css = _read(PLATES_CSS)
        assert "transition" not in css and "animation" not in css


# ---------------------------------------------------------------------------
# 6〜7. 学習者の画面（discuss.js）
# ---------------------------------------------------------------------------


class TestDiscussEntry:
    def test_section_only_when_plates_exist_and_closed_by_default(self):
        src = _read(DISCUSS_JS)
        block = _function_block(src, "renderVisualPlatesSection")
        assert "if (!plates.length" in block and 'return "";' in block
        details = re.findall(r"<details[^']*", block)
        assert details, "details が無い"
        for tag in details:
            assert " open" not in tag, tag

    def test_section_comes_after_discussion_seeds(self):
        block = _function_block(_read(DISCUSS_JS), "buildOpeningHtml")
        assert block.index("renderDiscussionSeedsSection(doc)") < block.index("renderVisualPlatesSection(doc)")

    def test_anchors_on_section_and_play_button(self):
        block = _function_block(_read(DISCUSS_JS), "renderVisualPlatesSection")
        assert 'data-ui-anchor="discuss.visual-plates"' in block
        assert 'data-ui-anchor="discuss.visual-plates-play"' in block
        assert "▶ 音声解説つきで再生" in block

    def test_audio_fetch_targets_are_the_two_learner_routes(self):
        src = _read(DISCUSS_JS)
        block = _function_block(src, "plateAudioFetcher")
        assert '"/learning/documents/" + encodeURIComponent(ctx.documentId)' in block
        assert '"/learning/courses/" + encodeURIComponent(ctx.courseId)' in block
        assert '"/visual-plates/" + encodeURIComponent(plateId) + "/audio"' in block
        assert "/admin" not in block
        # discuss.js の中で visual-plates を呼ぶのはこの関数だけ。
        assert src.count("/visual-plates/") == 1

    def test_uses_dto_label_and_does_not_record_viewing(self):
        src = _read(DISCUSS_JS)
        bind = _function_block(src, "bindVisualPlates")
        assert "labels: true" in bind
        assert "sendDiscussMetric" not in bind
        assert "setInterval" not in bind and "setTimeout" not in bind
        assert "localStorage" not in bind

    def test_render_happens_only_on_users_toggle(self):
        bind = _function_block(_read(DISCUSS_JS), "bindVisualPlates")
        assert '"toggle"' in bind
        # 開くのは本人が開いた区画を描き直しのあとも開いたままにするときだけ。
        assert bind.count("det.open = true") == 1
        assert "if (platesOpenKeys[key]) { det.open = true;" in bind


# ---------------------------------------------------------------------------
# 8. index.html
# ---------------------------------------------------------------------------


class TestIndexHtml:
    def test_script_order_and_css(self):
        html = _read(INDEX_HTML)
        assert '<link rel="stylesheet" href="/css/paper-plates.css?v=' in html
        assert html.index("/js/paper-plates.js?v=") < html.index("/js/discuss.js?v=")
        assert html.index("katex.min.js") < html.index("/js/paper-plates.js?v=")


# ---------------------------------------------------------------------------
# 9. 6 型の描画関数
# ---------------------------------------------------------------------------


class TestRenderers:
    def test_every_plate_type_has_a_renderer(self):
        src = _read(PLATES_JS) + _read(CHART_JS)
        names = {
            "glance": "renderGlance",
            "chain": "renderChain",
            "lanes": "renderLanes",
            "comparison": "renderComparison",
            "range": "renderRange",
            "premises": "renderPremises",
            "scene": "renderScene",
            "peaks": "renderPeaks",
            "plane_regions": "renderPlaneRegions",
            "elimination": "renderElimination",
            "scatter_pair": "renderScatterPair",
            "dist_shape": "renderDistShape",
            "curve_window": "renderCurveWindow",
            "fraction_bars": "renderFractionBars",
            "inflow": "renderInflow",
            "rescaled_ruler": "renderRescaledRuler",
            "mix_separate": "renderMixSeparate",
            "scale_layers": "renderScaleLayers",
        }
        # v3 の対象の像 14 種は別ファイルの registerPicture で登録する（TestObjectImageRenderers）。
        assert tuple(names) == tuple(t for t in pv_schema.PLATE_TYPES if t not in pv_schema.OBJECT_IMAGE_PLATE_TYPES)
        for plate_type, fn in names.items():
            assert "function " + fn + "(" in src, fn
            # 文の箱 6 種は核の表、量の模式図 12 種は paper-plates-chart.js の登録口（設計書 §20）。
            assert (plate_type + ": " + fn in src) or ('PP.registerPicture("' + plate_type + '", ' + fn + ", " in src), plate_type

    def test_range_svg_is_built_with_dom_api(self):
        block = _function_block(_read(PLATES_JS), "renderRangeSvg")
        assert "svgEl(" in block
        assert "innerHTML" not in block

    def test_broken_plate_is_skipped_without_throwing(self):
        block = _function_block(_read(PLATES_JS), "buildPlate")
        assert "try {" in block and "catch (e)" in block and "return null;" in block

    def test_spec_key_matches_schema(self):
        assert "plate.plate_spec" in _read(PLATES_JS)
        assert pv_schema.SPEC_KEY == "plate_spec"


# ---------------------------------------------------------------------------
# 10. アンカーの 3 点セット
# ---------------------------------------------------------------------------


class TestAnchors:
    def test_anchor_ids_known_and_mapped_to_student_sections(self):
        manual = _read(MANUAL)
        for anchor_id, section in (
            ("discuss.visual-plates", "visual-plates"),
            ("discuss.visual-plates-play", "visual-plates-play"),
        ):
            assert anchor_id in KNOWN_UI_ANCHOR_IDS
            assert UI_ANCHORS[anchor_id] == "student/02-student.md#" + section
            assert "{#" + section + "}" in manual

    def test_manual_sections_do_not_name_internals(self):
        manual = _read(MANUAL)
        start = manual.index("{#visual-plates}")
        end = manual.index("{#discuss-scope-toggle}")
        section = manual[start:end]
        for word in ("/api/", "visual_plates", "plate_id", "PaperPlates", "KaTeX"):
            assert word not in section, word


class TestUnreviewedNotice:
    """PV-O1「見せる」: 承認前の図の事実文は、サーバの値を素通しで描く（JS に文言を焼き込まない）。"""

    def test_renderer_and_entry_pass_through_server_notice(self):
        from pathlib import Path

        js_dir = Path(__file__).resolve().parents[2] / "frontend" / "public" / "js"
        plates = (js_dir / "paper-plates.js").read_text(encoding="utf-8")
        discuss = (js_dir / "discuss.js").read_text(encoding="utf-8")
        assert "plate.unreviewed_notice" in plates and "pp-unreviewed" in plates
        assert "unreviewed_notice" in discuss
        for src in (plates, discuss):
            assert "教員はまだ確認していません" not in src


# ---------------------------------------------------------------------------
# 11. 文ごとの強調（動画の演出 §17.2・§17.3）
# ---------------------------------------------------------------------------

#: §17.3 の表（型 → キーの形）と、paper-plates.js の中でそのキーを組み立てる式。
#: 実レンダラで全キーが要素に当たることは videorenderer の結合確認（docker）で見る。
_KEY_SHAPES = {
    "glance": {"question": '"question"', "approach": '"approach"', "finding": '"finding"'},
    "chain": {"nodes/{i}": '"nodes/" + i'},
    "lanes": {
        "lanes/{i}/cells/{j}": '"lanes/" + i + "/cells/" + c',
        "lanes/{i}/result": '"lanes/" + i + "/result"',
        "tally": '"tally"',
        "formula": '"formula"',
    },
    "comparison": {"rows/{i}": '"rows/" + r', "columns/{j}": '"columns/" + c'},
    "range": {
        "box": '"box"',
        "reference": '"reference"',
        "excluded/{i}": '"excluded/" + i',
        "conditions/{i}": '"conditions/" + j',
    },
    "premises": {"lede": '"lede"', "items/{i}": '"items/" + i'},
}


def _shape(key: str, plate_type: str) -> str:
    parts = key.split("/")
    out = []
    seen = 0
    for part in parts:
        if part.isdigit():
            out.append("{i}" if seen == 0 else "{j}")
            seen += 1
        else:
            out.append(part)
    shape = "/".join(out)
    if plate_type == "comparison" and shape == "columns/{i}":
        shape = "columns/{j}"
    return shape


class TestBeatKeys:
    def test_every_key_shape_is_built_in_the_renderer(self):
        src = _read(PLATES_JS)
        assert 'var KEY_ATTR = "data-pp-key";' in src
        for plate_type, shapes in _KEY_SHAPES.items():
            for shape, expr in shapes.items():
                assert expr in src, (plate_type, shape, expr)

    def test_shapes_cover_the_python_enumeration_of_the_sample(self):
        import json

        from core.visual_explainer.targets import enumerate_targets

        fixture = ROOT / "backend" / "tests" / "fixtures" / "visual_explainer" / "arxiv_2407_01221_plates.json"
        plates = json.loads(fixture.read_text(encoding="utf-8"))["plates"]
        seen_types = set()
        for plate in plates:
            plate_type = plate["plate_type"]
            seen_types.add(plate_type)
            keys = [t["key"] for t in enumerate_targets(plate_type, plate["spec"])]
            assert keys, plate_type
            for key in keys:
                assert _shape(key, plate_type) in _KEY_SHAPES[plate_type], (plate_type, key)
        # 文の箱の 6 型（絵の型 12 種は TestPictureTypes が picture_plates.json で見る）。
        assert seen_types == set(_KEY_SHAPES)
        assert set(_KEY_SHAPES) | set(_PICTURE_KEY_SHAPES) | set(pv_schema.OBJECT_IMAGE_PLATE_TYPES) == set(
            pv_schema.PLATE_TYPES
        )

    def test_comparison_column_key_reaches_body_cells(self):
        block = _function_block(_read(PLATES_JS), "renderComparison")
        assert 'keyed(td, "columns/" + k)' in block

    def test_apply_beat_and_durations_are_public(self):
        src = _read(PLATES_JS)
        assert "function applyBeat(rootEl, beats, index)" in src
        assert "function beatDurations(beats, totalMs)" in src
        assert "applyBeat: applyBeat" in src and "beatDurations: beatDurations" in src
        assert re.search(r"var BEAT_MIN_MS = 1200;", src)

    def test_apply_beat_rules(self):
        block = _function_block(_read(PLATES_JS), "applyBeat")
        for cls in ("pp-focus", "pp-dim", "pp-pending", "pp-emphasis", "pp-beat-active"):
            assert cls in _read(PLATES_JS), cls
        # どの文でも読まれない部品は最初から薄く（演出の無い図では誰も薄くしない）。focus の無い文では
        # 既に読んだ部品を薄くしない。
        assert "if (first < 0) {" in block and "if (anyFocus) setClass(node, \"pp-dim\", true);" in block
        # 何も指さない文（focus が空・図に無いキーだけ）は直前の強調を保つ。最初からなら通常表示。
        assert "while (at >= 0 && !focusIn(list[at]).length) at--;" in block
        assert 'if (at < 0) {\n      setClass(rootEl, "pp-beat-active", false);' in block
        assert "first > idx" in block
        # 印は文字（textContent）で差し込む。innerHTML を使わない。
        assert "innerHTML" not in block
        assert 'el("span", "pp-key-badge", KEY_BADGE_TEXT)' in block

    def test_css_has_beat_classes_without_hiding(self):
        css = _read(PLATES_CSS)
        for cls in (".pp-focus", ".pp-dim", ".pp-pending", ".pp-emphasis", ".pp-key-badge", ".pp-beat-active"):
            assert cls in css, cls
        pending = re.search(r"\.pp-pending\s*\{([^}]*)\}", css)
        assert pending and "opacity" in pending.group(1)
        assert "visibility" not in pending.group(1) and "display" not in pending.group(1)
        # SVG（range 型）の部品にも効く
        assert "svg .pp-focus" in css and "svg .pp-emphasis" in css


# ---------------------------------------------------------------------------
# 12. 絵の型（模式図）12 種（v2 の契約 §2・§3）
# ---------------------------------------------------------------------------

#: 契約 §2 の部品のキー（Python ``targets.enumerate_targets`` と同じ文字列）と、paper-plates.js の中で
#: そのキーを組み立てる式。
_PICTURE_KEY_SHAPES = {
    "scene": {"items/{i}": '"items/" + i'},
    "peaks": {"peaks/{i}": '"peaks/" + idx', "areas": '"areas"', "reference": '"reference"'},
    "plane_regions": {"regions/{i}": '"regions/" + i', "marker": '"marker"', "overlap": '"overlap"'},
    "elimination": {"tokens/{i}": '"tokens/" + i', "steps/{i}": '"steps/" + s', "result": '"result"'},
    "scatter_pair": {"left": '"left"', "right": '"right"', "link": '"link"'},
    "dist_shape": {"shapes/{i}": '"shapes/" + c', "reference": '"reference"'},
    "curve_window": {"curve": '"curve"', "features/{i}": '"features/" + k', "variant": '"variant"', "readout": '"readout"'},
    "fraction_bars": {"bars/{i}": '"bars/" + i', "conditions/{i}": '"conditions/" + c'},
    "inflow": {"panels/{i}": '"panels/" + i'},
    "rescaled_ruler": {"rulers/{i}": '"rulers/" + i', "link": '"link"'},
    "mix_separate": {"sources/{i}": '"sources/" + i', "mixed": '"mixed"', "separator": '"separator"', "outputs/{i}": '"outputs/" + m'},
    "scale_layers": {"large": '"large"', "small": '"small"', "window": '"window"', "effect": '"effect"'},
}

PICTURE_FIXTURE = ROOT / "backend" / "tests" / "fixtures" / "visual_explainer" / "picture_plates.json"


class TestPictureTypes:
    def test_picture_renderers_registered(self):
        # 量の模式図 12 種は paper-plates-chart.js が登録口から足す（核は空の表で始める）。
        src = _read(CHART_JS)
        for plate_type in _PICTURE_KEY_SHAPES:
            assert 'PP.registerPicture("' + plate_type + '", ' in src, plate_type
            assert re.search(r'PP\.registerPicture\("' + plate_type + r'", \w+, \{ group: "chart", wide: (true|false) \}\);', src), plate_type
        assert "var PICTURE_RENDERERS = {};" in _read(PLATES_JS)
        assert set(_PICTURE_KEY_SHAPES) <= set(pv_schema.PLATE_TYPES)

    def test_key_shapes_are_built_in_the_renderer(self):
        src = _read(CHART_JS)
        for plate_type, shapes in _PICTURE_KEY_SHAPES.items():
            for shape, expr in shapes.items():
                assert expr in src, (plate_type, shape, expr)

    def test_fixture_keys_match_the_contract_shapes(self):
        import json

        from core.visual_explainer.targets import enumerate_targets

        plates = json.loads(PICTURE_FIXTURE.read_text(encoding="utf-8"))
        seen = set()
        for plate in plates:
            plate_type = plate["plate_type"]
            if plate_type not in _PICTURE_KEY_SHAPES:
                continue
            seen.add(plate_type)
            for key in [t["key"] for t in enumerate_targets(plate_type, plate["spec"])]:
                shape = "/".join("{i}" if part.isdigit() else part for part in key.split("/"))
                assert shape in _PICTURE_KEY_SHAPES[plate_type], (plate_type, key)
        assert seen == set(_PICTURE_KEY_SHAPES)

    def test_pictures_are_svg_built_with_dom_api_and_text_in_labels(self):
        src = _read(PLATES_JS)
        start = src.index("function newPic(")
        end = src.index("var PICTURE_RENDERERS = {")
        block = _strip_comments(src[start:end])
        assert "innerHTML" not in block
        assert "innerHTML" not in _strip_comments(_read(CHART_JS))
        assert "svgEl(" in block
        # 文字はラベル（rich = textContent と KaTeX）で置く。
        assert 'rich("div", "pp-lbl ' in block

    def test_fixed_seed_and_no_math_random(self):
        src = _strip_comments(_read(PLATES_JS))
        assert "Math.random" not in src
        assert re.search(r"var PIC_SEED = \d+;", src)

    def test_no_numeric_ticks_in_pictures(self):
        # 軸は矢印と軸ラベルだけ（数値の目盛りの文字を作らない）。fmtNum を使うのは range 型だけ。
        src = _read(PLATES_JS)
        block = src[src.index("function newPic(") : src.index("var PICTURE_RENDERERS = {")]
        assert "fmtNum(" not in block

    def test_schematic_notice_and_legend_in_each_picture(self):
        block = _function_block(_read(PLATES_JS), "newPic")
        assert "plate.schematic_notice" in block
        assert '"pp-schematic"' in block
        assert '"pp-pic-legend"' in block

    def test_common_fields_section_and_general_note(self):
        block = _function_block(_read(PLATES_JS), "buildPlate")
        assert "plate.section_label" in block and '"pp-section ' in block
        assert "plate.general_note" in block and "plate.general_note_label" in block
        assert '"pp-general"' in block
        # 文言は DTO の素通し（JS に焼き込まない）。
        src = _read(PLATES_JS)
        for text in ("模式図です", "一般的な説明（論文の記述ではありません）"):
            assert text not in src, text

    def test_renderer_receives_the_plate(self):
        assert "renderer(spec, plate)" in _function_block(_read(PLATES_JS), "buildPlate")

    def test_global_legend_skips_picture_types(self):
        assert "isPictureType(" in _function_block(_read(PLATES_JS), "usedRoles")

    def test_section_titles_render_math(self):
        block = _function_block(_read(PLATES_JS), "renderSources")
        assert 'rich("p", "pp-src", "論文の節："' in block

    def test_glance_numbered_steps_with_arrows(self):
        block = _function_block(_read(PLATES_JS), "renderGlance")
        assert '"pp-glance-num"' in block and '"pp-glance-arrow"' in block

    def test_focus_on_svg_parts_uses_role_halo(self):
        css = _read(PLATES_CSS)
        for role in ("target", "nuisance", "observable", "neutral"):
            assert ".pp-k-" + role + ".pp-focus { filter: url(#pp-halo-" + role + "); }" in css
            assert ".pp-k-" + role + ".pp-emphasis { filter: url(#pp-halo-em-" + role + "); }" in css
        assert "function ensureHaloDefs()" in _read(PLATES_JS)

    def test_emphasis_does_not_scale(self):
        css = _read(PLATES_CSS)
        rule = re.search(r"\.pp-beat-active \.pp-emphasis \{([^}]*)\}", css)
        assert rule and "scale(" not in rule.group(1)
        assert "scale(1.0" not in css

    def test_badge_flows_inside_the_part(self):
        block = _function_block(_read(PLATES_JS), "applyBeat")
        assert "insertBefore(badge" in block



# ---------------------------------------------------------------------------
# 13. 第 2 周の是正（実物の論文 9 本の動画のコマから）
# ---------------------------------------------------------------------------


class TestRound2Fixes:
    def test_scene_icons_cover_schema_vocabulary(self):
        src = _read(CHART_JS)
        line = src[src.index("var SCENE_ICONS = [") : src.index("];", src.index("var SCENE_ICONS = ["))]
        for icon in pv_schema.SCENE_ICON_MEANINGS:
            assert '"' + icon + '"' in line, icon
            assert 'icon === "' + icon + '"' in _function_block(src, "drawIcon") or icon == "question", icon

    def test_peaks_reference_line_is_solid_and_keyed(self):
        block = _function_block(_read(CHART_JS), "renderPeaks")
        assert "spec.reference_label" in block and "spec.reference_position" in block
        assert 'p.part("reference"' in block and '"pp-ref-mark"' in block
        css = _read(PLATES_CSS)
        rule = re.search(r"\.pp-ref-mark \{([^}]*)\}", css)
        assert rule and "dasharray" not in rule.group(1)

    def test_range_does_not_draw_a_number_twice(self):
        block = _function_block(_read(PLATES_JS), "renderRangeSvg")
        assert "sameValue(ticksX[i], bx[0]) || sameValue(ticksX[i], bx[1])" in block
        assert "sameValue(ticksY[i], by[0]) || sameValue(ticksY[i], by[1])" in block
        # 言葉の軸名は斜体の大きな文字にしない。
        assert "pp-r-axt-words" in block and ".pp-r-axt.pp-r-axt-words" in _read(PLATES_CSS)

    def test_picture_beat_styles_are_scoped_away_from_range(self):
        css = _read(PLATES_CSS)
        assert ".pp-beat-active svg .pp-focus" not in css
        assert ".pp-beat-active .pp-range-svg .pp-focus" in css

    def test_labels_do_not_leave_one_character_lines(self):
        css = _read(PLATES_CSS)
        rule = re.search(r"\.pp-lbl \{([^}]*)\}", css).group(1)
        assert "text-wrap: balance" in rule and "word-break: auto-phrase" in rule and "line-break: strict" in rule
        assert ".pp-lbl-axis::after" not in css

    def test_halo_on_body_only_for_dense_parts(self):
        src = _read(CHART_JS)
        css = _read(PLATES_CSS)
        assert "g.pp-hbo.pp-focus" in css
        for fn in ("renderRescaledRuler", "renderElimination", "renderScene", "renderInflow"):
            assert "pp-hbo" in _function_block(src, fn), fn

    def test_fraction_fill_is_clipped_by_the_track(self):
        block = _function_block(_read(CHART_JS), "renderFractionBars")
        assert '"clip-path": "url(#" + clipB + ")"' in block

    def test_inflow_center_stretches_along_the_flow(self):
        block = _function_block(_read(CHART_JS), "renderInflow")
        assert 'p.add(g, "ellipse", { "class": "pp-core"' in block and "coreRot" in block

    def test_scale_layers_effect_runs_from_small_group_to_wave(self):
        block = _function_block(_read(CHART_JS), "renderScaleLayers")
        assert '"pp-effect-group"' in block and '"pp-effect-target"' in block



# ---------------------------------------------------------------------------
# 14. 第 3 周の是正
# ---------------------------------------------------------------------------


class TestRound3Fixes:
    def test_identical_peaks_are_dashed_and_shifted(self):
        block = _function_block(_read(CHART_JS), "renderPeaks")
        assert "pp-curve-dup" in block and "dup[idx] > 0" in block
        assert "goRight" in block
        assert ".pp-pic-svg .pp-curve-dup { stroke-dasharray" in _read(PLATES_CSS)

    def test_mix_separate_band_and_gate(self):
        block = _function_block(_read(CHART_JS), "renderMixSeparate")
        for cls in ('"pp-fk pp-mix-stripe"', '"pp-gate-body pp-hb"', '"pp-gate-wall"', "pp-route"):
            assert cls in block, cls
        # 目盛りの棒・よじれた線は使わない。
        assert "pp-sep-slit" not in block and "pp-braid" not in block

    def test_dist_shape_tail_inset(self):
        block = _function_block(_read(CHART_JS), "renderDistShape")
        assert '"pp-inset-frame"' in block and '"pp-zoom-src"' in block and '"pp-inset-ref"' in block

    def test_glance_badge_on_its_own_row(self):
        block = _function_block(_read(PLATES_JS), "applyBeat")
        assert 'classList(host).indexOf("pp-glance-cell") < 0' in block
        assert ".pp-glance-cell > .pp-key-badge" in _read(PLATES_CSS)

    def test_pending_keeps_color(self):
        css = _read(PLATES_CSS)
        assert ".pp-beat-active .pp-pic-svg .pp-pending { opacity: 0.12; filter: none; }" in css

    def test_region_leader_points_to_its_edge(self):
        block = _function_block(_read(CHART_JS), "renderPlaneRegions")
        assert "fromFn: edgePoint(gm3)" in block

    def test_sample_icon_is_not_a_beaker(self):
        block = _function_block(_read(CHART_JS), "drawIcon")
        start = block.index('icon === "sample"')
        seg = block[start : block.index('icon === "map"')]
        assert "Q28 92" not in seg  # ビーカーの輪郭をやめた
        assert '"pp-ico-box"' in seg


# ---------------------------------------------------------------------------
# 14. v3 対象の像 16 種（paper-plates-space.js / paper-plates-matter.js の registerPicture）
# ---------------------------------------------------------------------------

SPACE_JS = JS_DIR / "paper-plates-space.js"
MATTER_JS = JS_DIR / "paper-plates-matter.js"
ADMIN_HTML = ROOT / "frontend" / "public" / "admin.html"
STAGE_HTML = ROOT / "videorenderer" / "stage" / "stage.html"
VIDEO_DOCKERFILE = ROOT / "videorenderer" / "Dockerfile"

#: 契約 pv_v3 の部品のキーのうち、描画のソースに文字列で現れるべき断片（添字のキーは接頭辞）。
OBJECT_KEY_FRAGMENTS = {
    "curved_space": ['"surface"', '"bodies/"', '"path"', '"flat"'],
    "expanding_grid": ['"stages/"', '"objects"', '"wave"'],
    "structure_web": ['"nodes"', '"filaments"', '"voids"', '"observer"', '"box"'],
    "sightline_distortion": ['"observer"', '"real"', '"seen"', '"motion"', '"squashed"', '"stretched"'],
    "point_tuples": ['"points"', '"tuples/"', '"sightline"'],
    "nested_zoom": ['"levels/"'],
    "sky_shells": ['"observer"', '"shells/"', '"depth"', '"wedge"'],
    "clump_anatomy": ['"clump"', '"core"', '"members"', '"surround"', '"motion"'],
    "worldlines": ['"background"', '"bodies/"', '"exchange"', '"flat"'],
    "particle_decay": ['"channels/"', '"/parent"', '"/products/"', '"/via"', '"compare"'],
    "collision_event": ['"center"', '"layers/"', '"tracks/"', '"displaced"'],
    "apparatus": ['"callouts/"', '"caption"'],
    "landscape_surface": ['"surface"', '"ball"', '"height"', '"position"'],
    "projection_shadow": ['"region"', '"shadow"', '"true"', '"shift"'],
    "mesh_scales": ['"points"', '"coarse"', '"fine"', '"bars/"'],
    "fluid_response": ['"panels/"', '"medium"'],
    "structure_growth": ['"stages/"', '"variants/"', '"box"'],
    "field_map": ['"field"', '"probe"', '"value"', '"markers"'],
    "question_fork": ['"fact"', '"candidates/"', '"probe"'],
    "model_knobs": ['"machines/"', '"/knobs/"', '"input"', '"output"', '"compare"'],
}


def _object_js(plate_type: str) -> Path:
    return SPACE_JS if plate_type in pv_schema.SPACE_PLATE_TYPES else MATTER_JS


class TestObjectImageRenderers:
    def test_fragments_cover_the_contract_types(self):
        assert set(OBJECT_KEY_FRAGMENTS) == set(pv_schema.OBJECT_IMAGE_PLATE_TYPES)

    def test_every_object_type_is_registered_in_its_file(self):
        for plate_type in pv_schema.OBJECT_IMAGE_PLATE_TYPES:
            assert 'registerPicture("' + plate_type + '"' in _read(_object_js(plate_type)), plate_type

    def test_key_fragments_appear_in_the_renderer(self):
        for plate_type, fragments in OBJECT_KEY_FRAGMENTS.items():
            src = _read(_object_js(plate_type))
            for fragment in fragments:
                assert fragment in src, (plate_type, fragment)

    def test_fixture_keys_have_the_contract_prefixes(self):
        import json

        from core.visual_explainer.targets import enumerate_targets

        plates = json.loads(PICTURE_FIXTURE.read_text(encoding="utf-8"))
        for plate in plates:
            plate_type = plate["plate_type"]
            if plate_type not in OBJECT_KEY_FRAGMENTS:
                continue
            fragments = [f.strip('"') for f in OBJECT_KEY_FRAGMENTS[plate_type]]
            for target in enumerate_targets(plate_type, plate["spec"]):
                key = target["key"]
                assert any(key == f or key.startswith(f) or ("/" in f and f in "/" + key + "/") for f in fragments), (
                    plate_type,
                    key,
                )

    def test_es5_and_no_inner_html(self):
        for path in (SPACE_JS, MATTER_JS):
            code = _strip_comments(_read(path))
            assert not re.search(r"\b(const|let)\s", code), path.name
            assert "=>" not in code, path.name
            assert "`" not in code, path.name
            assert "innerHTML" not in code, path.name
            assert "insertAdjacentHTML" not in code and "document.write" not in code, path.name
            assert "Math.random" not in code, path.name

    def test_pages_and_video_stage_load_all_three_files(self):
        for page in (INDEX_HTML, ADMIN_HTML):
            html = _read(page)
            core_at = html.index("/js/paper-plates.js?v=")
            assert core_at < html.index("/js/paper-plates-space.js?v="), page.name
            assert core_at < html.index("/js/paper-plates-matter.js?v="), page.name
        stage = _read(STAGE_HTML)
        assert stage.index('src="paper-plates.js"') < stage.index('src="paper-plates-space.js"')
        assert stage.index('src="paper-plates.js"') < stage.index('src="paper-plates-matter.js"')
        docker = _read(VIDEO_DOCKERFILE)
        for name in ("paper-plates.js", "paper-plates-space.js", "paper-plates-matter.js"):
            assert "COPY frontend/public/js/" + name + " " in docker, name


# ---------------------------------------------------------------------------
# 20. 絵の部品ライブラリ（設計書 §20）: 4 ファイルへの分担・登録の宣言・呼び出し口・読み込み順
# ---------------------------------------------------------------------------

_LIBRARY_FILES = {
    "chart": JS_DIR / "paper-plates-chart.js",
    "space": JS_DIR / "paper-plates-space.js",
    "matter": JS_DIR / "paper-plates-matter.js",
}
_REGISTER_RE = re.compile(r'PP\.registerPicture\("(\w+)", (\w+), \{ group: "(\w+)", wide: (true|false) \}\);')


def _registrations():
    out = {}
    for group, path in _LIBRARY_FILES.items():
        src = _read(path)
        for m in _REGISTER_RE.finditer(src):
            out[m.group(1)] = {"file_group": group, "fn": m.group(2), "group": m.group(3), "wide": m.group(4) == "true", "src": src}
    return out


class TestPictureLibrary:
    def test_every_picture_type_is_registered_once_in_its_group_file(self):
        regs = _registrations()
        picture_types = [t for t in pv_schema.PLATE_TYPES if t not in ("glance", "chain", "lanes", "comparison", "range", "premises")]
        assert sorted(regs) == sorted(picture_types)
        for t, r in regs.items():
            assert r["group"] == r["file_group"], t
        # 量の模式図 12 種は chart、v3 の対象の像は space / matter。
        assert {t for t, r in regs.items() if r["group"] == "chart"} == set(_PICTURE_KEY_SHAPES)
        assert {t for t, r in regs.items() if r["group"] != "chart"} == set(pv_schema.OBJECT_IMAGE_PLATE_TYPES)

    def test_wide_declaration_matches_what_the_renderer_reads(self):
        for t, r in _registrations().items():
            body = _function_block(r["src"], r["fn"])
            reads = "_pp_layout" in body or "isWide(" in body
            assert reads == r["wide"], t

    def test_library_files_are_es5_without_inner_html(self):
        for path in _LIBRARY_FILES.values():
            code = _strip_comments(_read(path))
            assert not re.search(r"\bconst\s", code) and not re.search(r"\blet\s", code), path.name
            assert "=>" not in code and "`" not in code, path.name
            assert "innerHTML" not in code, path.name
            assert "Math.random" not in code, path.name

    def test_core_publishes_the_library_entry_points(self):
        src = _read(PLATES_JS)
        for name in ("pictureTypes: pictureTypes", "renderPicture: renderPicture", "describeKeys: describeKeys",
                     "registerPicture: registerPicture", "applyBeat: applyBeat", "layoutOverlays: layoutOverlays"):
            assert name in src, name
        block = _function_block(src, "registerPicture")
        assert "PICTURE_META" in block and "m.group" in block and "m.wide" in block
        # 核に量の模式図の描画関数は残さない。
        for fn in ("renderScene", "renderPeaks", "renderElimination", "renderScaleLayers"):
            assert "function " + fn + "(" not in src, fn
        # chart が使う核の道具を PaperPlates.pic に公開する。
        pic = src[src.index("    pic: {") : src.index("},", src.index("    pic: {"))]
        for tool in ("n1: n1", "wrapLines: wrapLines", "ANCHOR_ATTR: ANCHOR_ATTR", "PIC_SEED: PIC_SEED", "newPic: newPic"):
            assert tool in pic, tool

    def test_render_picture_draws_without_the_frame(self):
        block = _function_block(_read(PLATES_JS), "renderPicture")
        assert "attachOverlay(body, plate)" in block and "layoutOverlays(wrap)" in block
        assert 'pp-theme-dark' in block
        for frame in ("pp-fig-no", "pp-label", "pp-sources", "pp-unreviewed", "pp-title"):
            assert frame not in block, frame

    def test_load_order_core_chart_space_matter(self):
        names = ["paper-plates.js", "paper-plates-chart.js", "paper-plates-space.js", "paper-plates-matter.js"]
        for path in (INDEX_HTML, ADMIN_HTML, STAGE_HTML):
            html = _read(path)
            pos = [html.index(n + ('"' if path == STAGE_HTML else "?v=")) for n in names]
            assert pos == sorted(pos), path.name

    def test_video_image_copies_every_library_file(self):
        docker = _read(VIDEO_DOCKERFILE)
        ignore = _read(ROOT / "videorenderer" / "Dockerfile.dockerignore")
        for n in ("paper-plates.js", "paper-plates-chart.js", "paper-plates-space.js", "paper-plates-matter.js"):
            assert "COPY frontend/public/js/" + n + " /app/stage/" + n in docker, n
            assert "!frontend/public/js/" + n in ignore, n
