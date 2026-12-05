"""video-renderer — 論文の図解（PV層）の音声解説つき動画を描画する隔離サーバ（標準ライブラリ + Playwright + ffmpeg）。

設計: docs/features/paper_visual_explainer_design.md §17.6。

    GET  /health  -> {"ok": true}
    POST /render  {title, language, width, height, plates: [{plate, beats, audio_base64}]}
                  -> {"ok": true, "video_base64", "duration_ms"} | {"ok": false, "error"}

手順: 図ごとに音声を一時ファイルへ書き ``ffprobe`` で実測の長さを取る → 舞台（stage.html）で
``PaperPlates.beatDurations`` を評価 → 1 文 = 1 コマで撮る → ffmpeg で「コマ（長さ付き）+ 音声」の区間を作り、
冒頭の札（無音）と図のあいだの間（前のコマを保持）を入れて 1 本の MP4 に結合する。

- 外へ HTTP を出さない（ブラウザは file:// 以外の読み込みをすべて止める。compose でも内部ネットワークだけ）。
- 入力の文字は舞台で textContent / KaTeX を通す（HTML として解釈しない）。
- 同時に 1 件だけ処理する（ロック。処理中の 2 件目は busy で返す）。
- ffmpeg の失敗は stderr の末尾を短く切って error に入れる（成功と区別する）。
- playwright の import は関数の中に置く（テストが playwright の無い環境でこのモジュールを読めるように）。
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import shutil
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

# ---------------------------------------------------------------------------
# 上限と既定値
# ---------------------------------------------------------------------------

MAX_BODY_BYTES = 64 * 1024 * 1024
MAX_PLATES = 12
MAX_BEATS_PER_PLATE = 60
MAX_BEAT_TEXT_CHARS = 1000
MAX_FOCUS_PER_BEAT = 24
MAX_FOCUS_KEY_CHARS = 64
MAX_TITLE_CHARS = 300
MAX_AUDIO_BYTES_PER_PLATE = 16 * 1024 * 1024
MIN_WIDTH, MAX_WIDTH = 640, 1920
MIN_HEIGHT, MAX_HEIGHT = 360, 1080
DEFAULT_WIDTH, DEFAULT_HEIGHT = 1280, 720
LANGUAGES = ("ja", "en")

TITLE_CARD_MS = 2500
GAP_MS = 600
FPS = 25
# 音声の無い図の長さの見積もり（paper-plates.js の fallbackMs・app.js の simulatePlayback と同じ値）:
# 日本語 300 字/分 = 1 字 200ms、英語 150 語/分 = 1 語 400ms、下限 3 秒。
ESTIMATE_MIN_MS = 3000
ESTIMATE_MS_PER_CHAR = 200
ESTIMATE_MS_PER_WORD = 400

ERROR_TAIL_CHARS = 600
FFMPEG_TIMEOUT_S = 600
PAGE_TIMEOUT_MS = 30_000

STAGE_DIR = os.environ.get("VIDEO_RENDERER_STAGE_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "stage"))
TMP_ROOT = os.environ.get("VIDEO_RENDERER_TMP", "/tmp")
PORT = int(os.environ.get("VIDEO_RENDERER_PORT", "8090"))

_LOCK = threading.Lock()


class RenderError(Exception):
    """描画の失敗（error に入れる短い事実文を持つ）。"""


# ---------------------------------------------------------------------------
# 純関数（テストが直接呼ぶ）
# ---------------------------------------------------------------------------


def estimate_duration_ms(text: str, language: str) -> int:
    """音声の無い図の長さ（ms）。日本語は空白を除いた字数、英語は語数で見積もる。"""
    text = text if isinstance(text, str) else ""
    if language == "en":
        words = len(text.split())
        return max(ESTIMATE_MIN_MS, words * ESTIMATE_MS_PER_WORD)
    chars = len("".join(text.split()))
    return max(ESTIMATE_MIN_MS, chars * ESTIMATE_MS_PER_CHAR)


def tail(text: Any, limit: int = ERROR_TAIL_CHARS) -> str:
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    text = str(text or "").strip()
    return text if len(text) <= limit else "…" + text[-limit:]


def _check_int(value: Any, lo: int, hi: int, name: str, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(name + " は整数で指定してください")
    if not lo <= value <= hi:
        raise ValueError("{} は {}〜{} の範囲で指定してください".format(name, lo, hi))
    return value


def validate_request(payload: Any) -> dict:
    """入力を検査して正規化した dict を返す。不正なら ValueError（文言は error にそのまま入る）。"""
    if not isinstance(payload, dict):
        raise ValueError("JSON のオブジェクトを送ってください")
    title = payload.get("title", "")
    if not isinstance(title, str):
        raise ValueError("title は文字列で指定してください")
    if len(title) > MAX_TITLE_CHARS:
        raise ValueError("title が長すぎます")
    language = payload.get("language", "ja")
    if language not in LANGUAGES:
        raise ValueError("language は ja か en を指定してください")
    width = _check_int(payload.get("width"), MIN_WIDTH, MAX_WIDTH, "width", DEFAULT_WIDTH)
    height = _check_int(payload.get("height"), MIN_HEIGHT, MAX_HEIGHT, "height", DEFAULT_HEIGHT)
    if width % 2 or height % 2:
        raise ValueError("width と height は偶数で指定してください（H.264 の制約）")
    plates = payload.get("plates")
    if not isinstance(plates, list) or not plates:
        raise ValueError("plates に図を 1 枚以上入れてください")
    if len(plates) > MAX_PLATES:
        raise ValueError("図は {} 枚までです".format(MAX_PLATES))
    out_plates = []
    for n, item in enumerate(plates):
        where = "plates[{}]".format(n)
        if not isinstance(item, dict) or not isinstance(item.get("plate"), dict):
            raise ValueError(where + ".plate がありません")
        beats = item.get("beats") or []
        if not isinstance(beats, list) or len(beats) > MAX_BEATS_PER_PLATE:
            raise ValueError(where + ".beats は {} 個までの配列です".format(MAX_BEATS_PER_PLATE))
        norm_beats = []
        for m, beat in enumerate(beats):
            if not isinstance(beat, dict) or not isinstance(beat.get("text", ""), str):
                raise ValueError("{}.beats[{}] が不正です".format(where, m))
            text = beat.get("text", "")
            if len(text) > MAX_BEAT_TEXT_CHARS:
                raise ValueError("{}.beats[{}].text が長すぎます".format(where, m))
            focus = beat.get("focus") or []
            if not isinstance(focus, list) or len(focus) > MAX_FOCUS_PER_BEAT:
                raise ValueError("{}.beats[{}].focus が不正です".format(where, m))
            keys = []
            for key in focus:
                if not isinstance(key, str) or not key or len(key) > MAX_FOCUS_KEY_CHARS:
                    raise ValueError("{}.beats[{}].focus のキーが不正です".format(where, m))
                keys.append(key)
            norm_beats.append({"text": text, "focus": keys, "emphasis": bool(beat.get("emphasis"))})
        audio_b64 = item.get("audio_base64") or ""
        if not isinstance(audio_b64, str):
            raise ValueError(where + ".audio_base64 は文字列で指定してください")
        try:
            audio = base64.b64decode(audio_b64, validate=True) if audio_b64 else b""
        except (binascii.Error, ValueError):
            raise ValueError(where + ".audio_base64 を base64 として読めません") from None
        if len(audio) > MAX_AUDIO_BYTES_PER_PLATE:
            raise ValueError(where + " の音声が大きすぎます")
        out_plates.append({"plate": item["plate"], "beats": norm_beats, "audio": audio})
    return {"title": title, "language": language, "width": width, "height": height, "plates": out_plates}


def plate_text(plate: dict) -> str:
    """図の読み上げ原稿（beats が空・音声が無い図の長さの見積もりと字幕に使う）。"""
    for key in ("narration", "caption", "title"):
        value = plate.get(key) if isinstance(plate, dict) else None
        if isinstance(value, str) and value.strip():
            return value
    return ""


def frame_list_text(frames: list[tuple[str, int]]) -> str:
    """ffmpeg の concat demuxer の入力（コマのパスと長さ）。最後のコマは長さの後にもう一度書く（ffmpeg の作法）。"""
    if not frames:
        raise ValueError("コマがありません")
    lines = []
    for path, ms in frames:
        lines.append("file '{}'".format(path.replace("'", "'\\''")))
        lines.append("duration {:.3f}".format(max(1, int(ms)) / 1000.0))
    lines.append("file '{}'".format(frames[-1][0].replace("'", "'\\''")))
    return "\n".join(lines) + "\n"


def segment_args(list_path: str, audio_path: str | None, duration_ms: int, out_path: str, width: int, height: int) -> list[str]:
    """1 区間（コマの列 + 音声）を MP4 にする ffmpeg の引数。音声が無ければ無音を入れる。

    音声は ``apad`` で無音を足して区間の長さ（= 音声の長さ + 図のあいだの間）まで延ばし、``-t`` で切る。
    """
    seconds = "{:.3f}".format(max(1, int(duration_ms)) / 1000.0)
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", list_path]
    if audio_path:
        args += ["-i", audio_path]
    else:
        args += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    args += [
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", "scale={}:{}:flags=lanczos,fps={},format=yuv420p".format(width, height, FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-af", "apad",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-t", seconds, out_path,
    ]
    return args


def join_args(list_path: str, out_path: str) -> list[str]:
    """区間を 1 本につなぐ ffmpeg の引数（再エンコードしない・``+faststart``）。"""
    return ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", list_path,
            "-c", "copy", "-movflags", "+faststart", out_path]


def segment_list_text(paths: list[str]) -> str:
    return "".join("file '{}'\n".format(p.replace("'", "'\\''")) for p in paths)


def probe_args(path: str) -> list[str]:
    return ["ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", path]


def stage_meta(job: dict, index: int) -> dict:
    return {
        "index": index,
        "count": len(job["plates"]),
        "plateTypes": [str(p["plate"].get("plate_type") or "") for p in job["plates"]],
        "docTitle": job["title"],
        "fallbackCaption": "",
    }


# ---------------------------------------------------------------------------
# 外部コマンド
# ---------------------------------------------------------------------------


def _run(args: list[str], what: str) -> None:
    try:
        proc = subprocess.run(args, capture_output=True, timeout=FFMPEG_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        raise RenderError(what + " が時間内に終わりませんでした") from None
    except OSError as exc:
        raise RenderError(what + " を起動できませんでした: " + tail(exc)) from None
    if proc.returncode != 0:
        raise RenderError("{} が失敗しました（終了コード {}）: {}".format(what, proc.returncode, tail(proc.stderr)))


def probe_ms(path: str) -> int:
    try:
        proc = subprocess.run(probe_args(path), capture_output=True, timeout=60, check=False)
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise RenderError("音声の長さを測れませんでした: " + tail(exc)) from None
    if proc.returncode != 0:
        raise RenderError("音声を読めませんでした: " + tail(proc.stderr))
    try:
        return max(0, int(round(float(proc.stdout.decode().strip()) * 1000)))
    except ValueError:
        raise RenderError("音声の長さを読めませんでした") from None


# ---------------------------------------------------------------------------
# 描画
# ---------------------------------------------------------------------------


def _open_page(pw, width: int, height: int):
    browser = pw.chromium.launch(args=["--disable-dev-shm-usage", "--disable-gpu", "--no-first-run"])
    context = browser.new_context(
        viewport={"width": width, "height": height},
        device_scale_factor=1,
        reduced_motion="reduce",
        locale="ja-JP",
        java_script_enabled=True,
    )
    page = context.new_page()
    page.set_default_timeout(PAGE_TIMEOUT_MS)

    # 舞台の外への読み込みはすべて止める（外へ出ない）。
    def _route(route):
        if route.request.url.startswith("file://"):
            route.continue_()
        else:
            route.abort()

    page.route("**/*", _route)
    page.goto("file://" + os.path.join(STAGE_DIR, "stage.html"), wait_until="load")
    page.wait_for_function("() => !!(window.Stage && window.PaperPlates && window.katex)")
    return browser, page


def render_job(job: dict, workdir: str) -> tuple[bytes, int]:
    from playwright.sync_api import sync_playwright  # 関数の中で import（テスト環境に無くてもよい）

    width, height = job["width"], job["height"]
    segments: list[str] = []
    with sync_playwright() as pw:
        browser, page = _open_page(pw, width, height)
        try:
            # 冒頭の札（無音）
            subtitle = "{} 枚の図と音声解説".format(len(job["plates"])) if job["language"] == "ja" else ""
            page.evaluate("([t, s]) => window.Stage.title(t, s)", [job["title"], subtitle])
            title_png = os.path.join(workdir, "title.png")
            page.screenshot(path=title_png)
            segments.append(_make_segment(workdir, "s00", [(title_png, TITLE_CARD_MS)], None, TITLE_CARD_MS, width, height))

            last = len(job["plates"]) - 1
            for n, item in enumerate(job["plates"]):
                plate, beats = item["plate"], item["beats"]
                audio_path = None
                if item["audio"]:
                    audio_path = os.path.join(workdir, "a{:02d}.mp3".format(n))
                    with open(audio_path, "wb") as fh:
                        fh.write(item["audio"])
                    audio_ms = probe_ms(audio_path)
                    if audio_ms <= 0:
                        audio_path = None
                if audio_path is None:
                    text = "".join(b["text"] for b in beats) or plate_text(plate)
                    audio_ms = estimate_duration_ms(text, job["language"])
                meta = stage_meta(job, n)
                frames: list[tuple[str, int]] = []
                if beats:
                    durations = page.evaluate("([b, t]) => window.PaperPlates.beatDurations(b, t)", [beats, audio_ms])
                    for i, beat in enumerate(beats):
                        page.evaluate("([p, b, i, m]) => window.Stage.show(p, b, i, m)", [plate, beats, i, meta])
                        png = os.path.join(workdir, "f{:02d}_{:02d}.png".format(n, i))
                        page.screenshot(path=png)
                        frames.append((png, int(durations[i])))
                else:
                    meta["fallbackCaption"] = plate_text(plate)
                    page.evaluate("([p, b, i, m]) => window.Stage.show(p, b, i, m)", [plate, [], -1, meta])
                    png = os.path.join(workdir, "f{:02d}_00.png".format(n))
                    page.screenshot(path=png)
                    frames.append((png, audio_ms))
                gap = GAP_MS if n < last else 0
                if gap:
                    # 図のあいだの間は前のコマを保持する（最後のコマを延ばす）。
                    frames[-1] = (frames[-1][0], frames[-1][1] + gap)
                segments.append(_make_segment(workdir, "s{:02d}".format(n + 1), frames, audio_path, audio_ms + gap, width, height))
        finally:
            browser.close()

    seg_list = os.path.join(workdir, "segments.txt")
    with open(seg_list, "w", encoding="utf-8") as fh:
        fh.write(segment_list_text(segments))
    out = os.path.join(workdir, "out.mp4")
    _run(join_args(seg_list, out), "動画の結合")
    duration_ms = probe_ms(out)
    with open(out, "rb") as fh:
        return fh.read(), duration_ms


def _make_segment(workdir: str, name: str, frames, audio_path, duration_ms: int, width: int, height: int) -> str:
    list_path = os.path.join(workdir, name + ".txt")
    with open(list_path, "w", encoding="utf-8") as fh:
        fh.write(frame_list_text(frames))
    out = os.path.join(workdir, name + ".mp4")
    _run(segment_args(list_path, audio_path, duration_ms, out, width, height), "区間 " + name + " の書き出し")
    return out


def handle_render(payload: Any) -> tuple[int, dict]:
    try:
        job = validate_request(payload)
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}
    if not _LOCK.acquire(blocking=False):
        return 503, {"ok": False, "error": "別の動画を描画中です。終わってからもう一度送ってください"}
    workdir = None
    try:
        workdir = tempfile.mkdtemp(prefix="pv-render-", dir=TMP_ROOT if os.path.isdir(TMP_ROOT) else None)
        video, duration_ms = render_job(job, workdir)
        return 200, {"ok": True, "video_base64": base64.b64encode(video).decode("ascii"), "duration_ms": duration_ms}
    except RenderError as exc:
        return 500, {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 — 描画の失敗は成功と区別して返す
        return 500, {"ok": False, "error": "描画に失敗しました: " + tail(repr(exc), 300)}
    finally:
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)
        _LOCK.release()


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    server_version = "video-renderer"

    def _send(self, status: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send(200, {"ok": True})
        else:
            self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/render":
            self._send(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = -1
        if length <= 0 or length > MAX_BODY_BYTES:
            self._send(413, {"ok": False, "error": "リクエストの大きさが範囲外です（上限 64MB）"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send(400, {"ok": False, "error": "JSON を読めません"})
            return
        status, body = handle_render(payload)
        self._send(status, body)

    def log_message(self, fmt: str, *args: Any) -> None:  # 本文を出さず、要求の行だけ残す
        print("video-renderer: " + (fmt % args), flush=True)


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("video-renderer: listening on {}".format(PORT), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
