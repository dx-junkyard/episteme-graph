"""video-renderer（論文の図解の動画の描画コンテナ）の静的ガードレールと純関数の単体テスト。

設計: ``docs/features/paper_visual_explainer_design.md`` §17.6。

固定すること:

1. イメージは共有レンダラ（``frontend/public/js/paper-plates.js`` と ``css/paper-plates.css``）を COPY し、
   ``videorenderer/`` の中にレンダラの複製を持たない。
2. compose の ``video-renderer`` はポートを公開せず、外へ出られない内部ネットワークだけに居る。
   api-server はそのネットワークに参加し、``depends_on`` には入れない（描画コンテナが無くても起動できる）。
3. ``server.py`` は外へ HTTP を出すコードを持たない。playwright の import は関数の中だけ。
4. 入力の上限（図 12 枚・リクエスト 64MB・幅と高さの範囲）と、長さの見積もり・ffmpeg の引数の組み立て。

``server.py`` は playwright の無い環境でも import できる（このテストはパスで読み込む）。
"""

from __future__ import annotations

import ast
import base64
import importlib.util
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
VR_DIR = ROOT / "videorenderer"
SERVER = VR_DIR / "server.py"
DOCKERFILE = VR_DIR / "Dockerfile"
DOCKERIGNORE = VR_DIR / "Dockerfile.dockerignore"
COMPOSE = ROOT / "docker-compose.yml"
STAGE_HTML = VR_DIR / "stage" / "stage.html"
STAGE_JS = VR_DIR / "stage" / "stage.js"


def _load_server():
    spec = importlib.util.spec_from_file_location("videorenderer_server", SERVER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


srv = _load_server()


# ---------------------------------------------------------------------------
# 1. レンダラは共有のファイルを COPY する
# ---------------------------------------------------------------------------


class TestDockerfile:
    def test_copies_the_shared_renderer(self):
        text = DOCKERFILE.read_text(encoding="utf-8")
        assert "COPY frontend/public/js/paper-plates.js /app/stage/paper-plates.js" in text
        assert "COPY frontend/public/css/paper-plates.css /app/stage/paper-plates.css" in text

    def test_no_copy_of_the_renderer_in_videorenderer(self):
        names = {p.name for p in VR_DIR.rglob("*") if p.is_file()}
        assert "paper-plates.js" not in names
        assert "paper-plates.css" not in names
        stage_js = STAGE_JS.read_text(encoding="utf-8")
        for fn in ("function renderChain", "function renderLanes", "function renderRangeSvg"):
            assert fn not in stage_js, fn
        assert "PaperPlates.render(" in stage_js and "PaperPlates.applyBeat(" in stage_js

    def test_katex_version_matches_the_learning_screen(self):
        text = DOCKERFILE.read_text(encoding="utf-8")
        index = (ROOT / "frontend" / "public" / "index.html").read_text(encoding="utf-8")
        assert "ARG KATEX_VERSION=0.16.11" in text
        assert "katex@0.16.11" in index

    def test_runs_as_non_root_with_fonts_and_ffmpeg(self):
        text = DOCKERFILE.read_text(encoding="utf-8")
        assert "USER renderer" in text
        assert "fonts-noto-cjk" in text and "ffmpeg" in text
        assert "playwright install --with-deps chromium" in text

    def test_build_context_is_narrowed(self):
        lines = [ln.strip() for ln in DOCKERIGNORE.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
        assert lines[0] == "*"
        assert "!frontend/public/js/paper-plates.js" in lines
        assert "!frontend/public/css/paper-plates.css" in lines

    def test_every_copied_file_passes_the_dockerignore(self):
        """Dockerfile が COPY するリポジトリ内のファイル・ディレクトリが、dockerignore の許可（!）で通っていること。"""
        allowed = {
            ln.strip()[1:].rstrip("/")
            for ln in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
            if ln.strip().startswith("!")
        }
        copied = []
        for line in DOCKERFILE.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[0] == "COPY" and not parts[1].startswith("--"):
                copied.extend(src.rstrip("/") for src in parts[1:-1])
        assert copied, "COPY が見つからない"
        for src in copied:
            assert src in allowed or any(src.startswith(a + "/") for a in allowed), src
        for name in ("paper-plates.js", "paper-plates-space.js", "paper-plates-matter.js"):
            assert "frontend/public/js/" + name in copied, name

    def test_stage_loads_nothing_from_outside(self):
        html = STAGE_HTML.read_text(encoding="utf-8")
        assert "http://" not in html and "https://" not in html
        assert 'src="paper-plates.js"' in html and 'href="paper-plates.css"' in html
        assert "innerHTML" not in STAGE_JS.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 2. compose
# ---------------------------------------------------------------------------


class TestCompose:
    @pytest.fixture(scope="class")
    def compose(self):
        return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))

    def test_service_has_no_ports_and_only_internal_network(self, compose):
        svc = compose["services"]["video-renderer"]
        assert "ports" not in svc and "expose" not in svc
        assert svc["networks"] == ["render-internal"]
        assert compose["networks"]["render-internal"]["internal"] is True
        assert svc["build"] == {"context": ".", "dockerfile": "videorenderer/Dockerfile"}

    def test_service_is_hardened(self, compose):
        svc = compose["services"]["video-renderer"]
        assert svc["cap_drop"] == ["ALL"]
        assert any("no-new-privileges" in s for s in svc["security_opt"])
        assert "/tmp" in svc["tmpfs"]
        assert svc["mem_limit"] and svc["pids_limit"] and svc["shm_size"]

    def test_api_server_reaches_it_without_depending_on_it(self, compose):
        api = compose["services"]["api-server"]
        assert "render-internal" in api["networks"]
        assert "video-renderer" not in (api.get("depends_on") or {})
        assert "http://video-renderer:8090" in api["environment"]["VIDEO_RENDERER_URL"]


# ---------------------------------------------------------------------------
# 3. 外へ出ない・playwright は関数の中
# ---------------------------------------------------------------------------


class TestServerIsolation:
    def test_no_outbound_http_code(self):
        tree = ast.parse(SERVER.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        for banned in ("urllib", "requests", "httpx", "socket", "aiohttp"):
            assert banned not in imported, banned
        # http はサーバ側（http.server）だけ
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("http"):
                assert node.module == "http.server", node.module
        src = SERVER.read_text(encoding="utf-8")
        assert "https://" not in src and "http.client" not in src

    def test_playwright_imported_only_inside_functions(self):
        tree = ast.parse(SERVER.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] + ([node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
                assert not any("playwright" in (n or "") for n in names)
        assert "from playwright.sync_api import sync_playwright" in SERVER.read_text(encoding="utf-8")

    def test_browser_blocks_non_file_requests(self):
        src = SERVER.read_text(encoding="utf-8")
        assert 'route.request.url.startswith("file://")' in src and "route.abort()" in src


# ---------------------------------------------------------------------------
# 4. 上限・純関数
# ---------------------------------------------------------------------------


def _req(**over):
    base = {
        "title": "論文",
        "language": "ja",
        "width": 1280,
        "height": 720,
        "plates": [{"plate": {"plate_type": "chain"}, "beats": [{"text": "一文。", "focus": ["nodes/0"], "emphasis": True}], "audio_base64": ""}],
    }
    base.update(over)
    return base


class TestLimits:
    def test_constants(self):
        assert srv.MAX_PLATES == 12
        assert srv.MAX_BODY_BYTES == 64 * 1024 * 1024
        assert (srv.MIN_WIDTH, srv.MAX_WIDTH) == (640, 1920)
        assert (srv.MIN_HEIGHT, srv.MAX_HEIGHT) == (360, 1080)
        assert srv.TITLE_CARD_MS == 2500 and srv.GAP_MS == 600 and srv.FPS == 25

    def test_valid_request_is_normalized(self):
        job = srv.validate_request(_req())
        assert job["width"] == 1280 and job["height"] == 720 and job["language"] == "ja"
        assert job["plates"][0]["beats"] == [{"text": "一文。", "focus": ["nodes/0"], "emphasis": True}]
        assert job["plates"][0]["audio"] == b""

    def test_audio_is_decoded(self):
        audio = base64.b64encode(b"ID3abc").decode()
        job = srv.validate_request(_req(plates=[{"plate": {}, "beats": [], "audio_base64": audio}]))
        assert job["plates"][0]["audio"] == b"ID3abc"

    @pytest.mark.parametrize(
        "over",
        [
            {"plates": []},
            {"plates": [{"plate": {}, "beats": []}] * 13},
            {"width": 4000},
            {"height": 100},
            {"width": 1281},
            {"width": True},
            {"language": "fr"},
            {"title": "x" * 301},
            {"plates": [{"plate": "nope"}]},
            {"plates": [{"plate": {}, "beats": [{"text": 1}]}]},
            {"plates": [{"plate": {}, "beats": [{"text": "a", "focus": [""]}]}]},
            {"plates": [{"plate": {}, "beats": [], "audio_base64": "!!!"}]},
        ],
    )
    def test_invalid_requests_are_rejected(self, over):
        with pytest.raises(ValueError):
            srv.validate_request(_req(**over))

    def test_handle_render_returns_error_without_rendering(self):
        status, body = srv.handle_render({"plates": []})
        assert status == 400 and body["ok"] is False and body["error"]


class TestPureFunctions:
    def test_estimate_duration(self):
        assert srv.estimate_duration_ms("", "ja") == 3000
        assert srv.estimate_duration_ms("あ" * 100, "ja") == 20000
        assert srv.estimate_duration_ms("あ い う", "ja") == 3000
        assert srv.estimate_duration_ms(" ".join(["word"] * 20), "en") == 8000
        assert srv.estimate_duration_ms("one two", "en") == 3000

    def test_frame_list_repeats_last_frame(self):
        text = srv.frame_list_text([("/tmp/a.png", 1200), ("/tmp/b.png", 2500)])
        lines = text.strip().splitlines()
        assert lines == ["file '/tmp/a.png'", "duration 1.200", "file '/tmp/b.png'", "duration 2.500", "file '/tmp/b.png'"]
        with pytest.raises(ValueError):
            srv.frame_list_text([])

    def test_segment_args_with_and_without_audio(self):
        with_audio = srv.segment_args("/tmp/l.txt", "/tmp/a.mp3", 4600, "/tmp/s.mp4", 1280, 720)
        assert with_audio[0] == "ffmpeg"
        assert "/tmp/a.mp3" in with_audio and "anullsrc=r=44100:cl=stereo" not in with_audio
        assert with_audio[with_audio.index("-t") + 1] == "4.600"
        assert "libx264" in with_audio and "yuv420p" in with_audio and "aac" in with_audio
        assert "apad" in with_audio
        silent = srv.segment_args("/tmp/l.txt", None, 2500, "/tmp/s.mp4", 1280, 720)
        assert "anullsrc=r=44100:cl=stereo" in silent
        assert silent[silent.index("-t") + 1] == "2.500"

    def test_join_args_faststart_and_copy(self):
        args = srv.join_args("/tmp/seg.txt", "/tmp/out.mp4")
        assert "+faststart" in args and args[args.index("-c") + 1] == "copy"
        assert srv.segment_list_text(["/tmp/a.mp4", "/tmp/b.mp4"]) == "file '/tmp/a.mp4'\nfile '/tmp/b.mp4'\n"

    def test_tail_cuts_long_stderr(self):
        assert srv.tail("x" * 2000, 100).startswith("…")
        assert len(srv.tail("x" * 2000, 100)) == 101
        assert srv.tail(b"abc") == "abc"

    def test_plate_text_and_meta(self):
        assert srv.plate_text({"narration": "", "caption": "説明", "title": "題"}) == "説明"
        job = srv.validate_request(_req())
        meta = srv.stage_meta(job, 0)
        assert meta == {"index": 0, "count": 1, "plateTypes": ["chain"], "docTitle": "論文", "fallbackCaption": ""}


# ---------------------------------------------------------------------------
# 6. 舞台の配置（v2 §3: 上部は構成の札 + 題、出所は下部の小さな帯。字幕と重ならない）
# ---------------------------------------------------------------------------


class TestStageLayout:
    def test_foot_band_sits_between_viewport_and_caption(self):
        html = STAGE_HTML.read_text(encoding="utf-8")
        assert 'id="st-foot"' in html and 'id="st-prov"' in html
        assert html.index('id="st-viewport"') < html.index('id="st-foot"') < html.index('id="st-caption"')
        # 論文の題は上部ではなく下部の帯に置く。
        assert html.index('id="st-doc"') > html.index('id="st-foot"')

    def test_provenance_is_moved_not_rebuilt(self):
        js = STAGE_JS.read_text(encoding="utf-8")
        assert "function moveProvenance(host)" in js
        for sel in ('".pp-label"', '".pp-reconstructed"', '".pp-unreviewed"', '".pp-sources"'):
            assert sel in js, sel
        assert "innerHTML" not in js
        # 強調はプロヴェナンスを移した後に当てる（帯の文字に強調のクラスが付かない）。
        assert js.index("moveProvenance(host);") < js.index("root.PaperPlates.applyBeat(host")

    def test_stage_css_foot_is_its_own_flex_row(self):
        css = (VR_DIR / "stage" / "stage.css").read_text(encoding="utf-8")
        assert ".st-foot {" in css and "flex: 0 0 auto" in css.split(".st-foot {")[1].split("}")[0]


    def test_stage_hides_notes_and_fills_the_frame(self):
        css = (VR_DIR / "stage" / "stage.css").read_text(encoding="utf-8")
        assert ".st-plate .pp-caption, .st-plate .pp-notes { display: none; }" in css
        assert ".st-plate.st-plate-text { width: 1180px; }" in css
        js = STAGE_JS.read_text(encoding="utf-8")
        assert 'board.style.minHeight' in js and "availH / s - h" in js
        assert '"st-plate-text"' in js or '" st-plate-text"' in js

    def test_stage_text_sizes_for_1280x720(self):
        css = (VR_DIR / "stage" / "stage.css").read_text(encoding="utf-8")
        for sel, minimum in ((".st-plate .pp-glance-text", 26), (".st-plate .pp-premise-line", 26), (".st-plate .pp-title", 30)):
            m = re.search(re.escape(sel) + r" \{ font-size: (\d+)px", css)
            assert m and int(m.group(1)) >= minimum, sel


    def test_caption_band_is_two_lines_fixed(self):
        css = (VR_DIR / "stage" / "stage.css").read_text(encoding="utf-8")
        cap = css.split(".st-caption {")[1].split("}")[0]
        assert "height: 112px" in cap and "min-height" not in cap
        assert "-webkit-line-clamp: 2" in css and "text-wrap: balance" in css.split(".st-caption-text {")[1].split("}")[0]
        js = STAGE_JS.read_text(encoding="utf-8")
        assert "var sizes = [26, 24, 22, 20, 18, 16];" in js
