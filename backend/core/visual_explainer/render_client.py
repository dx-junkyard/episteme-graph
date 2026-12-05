"""論文の図解 — 動画の描画コンテナ（``video-renderer``）の HTTP クライアント。

設計: ``docs/features/paper_visual_explainer_design.md`` §17.6。
``core/simulation_bridge/sandbox.py`` と同型（stdlib ``urllib``・``transport`` 注入・例外を外に出さない）。

契約: ``POST {base_url}/render`` に JSON
``{"title", "language", "width", "height", "plates": [{"plate", "beats", "audio_base64"}]}`` を送ると
``{"ok": true, "video_base64": str, "duration_ms": int}`` か ``{"ok": false, "error": str}`` が返る。

FastAPI / sqlalchemy / LLM を import しない。
"""

from __future__ import annotations

import base64
import binascii
import json
import socket
import urllib.error
import urllib.request
from typing import Any, Callable

from core.text_hygiene import strip_control_sequences

__all__ = ["RenderClient", "RenderUnreachable", "render_client_from_settings"]

#: エラー文の上限（描画コンテナの出力をそのまま流さない）。
_ERROR_MAX_CHARS = 500
#: 未設定・不達のときのエラーの語（教員向けの事実文は ``video.py`` が持つ）。
ERROR_NOT_CONFIGURED = "not_configured"
ERROR_UNREACHABLE = "unreachable"

Transport = Callable[[dict], dict]


class RenderUnreachable(Exception):
    """描画コンテナへ到達できない（接続拒否・名前解決失敗・タイムアウト）。transport が投げてよい。"""


def _clip(text: Any) -> str:
    return strip_control_sequences(str(text or ""))[:_ERROR_MAX_CHARS]


def _failure(error: str) -> dict:
    return {"ok": False, "video_bytes": None, "duration_ms": 0, "error": _clip(error)}


class RenderClient:
    """``video-renderer`` への同期クライアント。``render()`` は例外を外に出さない。"""

    def __init__(self, base_url: str, *, timeout_s: float, transport: Transport | None = None) -> None:
        self.base_url = (base_url or "").strip().rstrip("/")
        try:
            value = float(timeout_s)
        except (TypeError, ValueError):
            value = 0.0
        self.timeout_s = value if value > 0 else 600.0
        self._transport = transport

    @property
    def configured(self) -> bool:
        return bool(self.base_url)

    def _default_transport(self, payload: dict) -> dict:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/render",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s + 10.0) as response:  # noqa: S310 (宛先は設定値のみ)
                raw = response.read()
                status = getattr(response, "status", 200)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                detail = ""
            raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
            raise RenderUnreachable(str(exc)) from exc
        if not (200 <= int(status) < 300):
            raise RuntimeError(f"HTTP {status}")
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"応答を JSON として読めません: {exc}") from exc

    def render(self, payload: dict) -> dict:
        """``{"ok": bool, "video_bytes": bytes|None, "duration_ms": int, "error": str}`` を返す。"""
        if not self.configured:
            return _failure(ERROR_NOT_CONFIGURED)
        transport = self._transport or self._default_transport
        try:
            response = transport(payload)
        except (RenderUnreachable, socket.timeout, TimeoutError, ConnectionError) as exc:
            return _failure(f"{ERROR_UNREACHABLE}: {exc}")
        except Exception as exc:  # noqa: BLE001 — 非 2xx・壊れた応答
            return _failure(str(exc))
        if not isinstance(response, dict):
            return _failure("描画コンテナの応答の形が不正です。")
        if response.get("ok") is not True:
            return _failure(response.get("error") or "描画に失敗しました。")
        encoded = response.get("video_base64")
        if not isinstance(encoded, str) or not encoded:
            return _failure("描画コンテナの応答に動画がありません。")
        try:
            video = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            return _failure("描画コンテナの動画を読めません。")
        if not video:
            return _failure("描画コンテナの応答に動画がありません。")
        try:
            duration_ms = max(0, int(response.get("duration_ms") or 0))
        except (TypeError, ValueError):
            duration_ms = 0
        return {"ok": True, "video_bytes": video, "duration_ms": duration_ms, "error": ""}


def render_client_from_settings(settings: Any = None, *, transport: Transport | None = None) -> RenderClient:
    """``Settings`` の ``video_renderer_url`` / ``visual_explainer_video_timeout_seconds`` から組み立てる。"""
    if settings is None:
        from core.config import get_settings

        settings = get_settings()
    base_url = str(getattr(settings, "video_renderer_url", "") or "")
    timeout_s = getattr(settings, "visual_explainer_video_timeout_seconds", 600) or 600
    return RenderClient(base_url, timeout_s=timeout_s, transport=transport)
