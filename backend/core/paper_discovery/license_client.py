"""arXiv の OAI-PMH へライセンスを 1 回問い合わせるクライアント。

設計正本: ``docs/features/paper_license_design.md``（LC-3 外部の行儀）。

arXiv の検索 API（Atom）はライセンスを返さない。ライセンスは OAI-PMH の
``metadataPrefix=arXiv`` の記録にだけ載る。宛先は定数ホストに固定し、検索 API とは
別のホストなのでスロットルの状態も別に持つ（``citation_client`` と同じ作法）。

規律（PD7 継承）:
- 1 回の呼び出し = HTTP 1 回。リトライしない。
- 最小間隔 3 秒。
- 429 を受けたら窓を立て、窓の間は HTTP を出さずに失敗を返す（待ち直さない）。
- 失敗は例外で返す。呼び出し側は「未確認」のまま進める（取得を止めない）。
"""

from __future__ import annotations

import threading
import time
from typing import Optional

import requests

from core.paper_discovery import license as license_core
from core.paper_discovery.schema import normalize_arxiv_id

#: 宛先（定数。引数・env で差し替えない）。
ARXIV_OAI_HOST = "oaipmh.arxiv.org"

_MIN_INTERVAL_SECONDS = 3.0
DEFAULT_TIMEOUT_SECONDS = 20.0
RATE_LIMITED_STATUS = 429

_throttle_lock = threading.Lock()
_last_request_at: Optional[float] = None
_cooldown_until: Optional[float] = None


class LicenseLookupError(Exception):
    """ライセンスを確かめられなかった（到達・応答・パースの失敗）。"""


class LicenseRateLimitedError(LicenseLookupError):
    """arXiv 側のアクセス制限（HTTP 429）で確かめられなかった。"""


def _oai_url() -> str:
    return f"https://{ARXIV_OAI_HOST}/oai"


def _throttle() -> None:
    global _last_request_at
    with _throttle_lock:
        now = time.monotonic()
        if _last_request_at is not None:
            wait = _MIN_INTERVAL_SECONDS - (now - _last_request_at)
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
        _last_request_at = now


def reset_throttle() -> None:
    """スロットルと窓を初期化する（テスト用。本番コードから呼ばない）。"""
    global _last_request_at, _cooldown_until
    with _throttle_lock:
        _last_request_at = None
        _cooldown_until = None


def _cooldown_seconds() -> float:
    try:
        from core.config import get_settings

        return max(0.0, float(get_settings().arxiv_rate_limit_cooldown_seconds))
    except Exception:
        return 600.0


def cooldown_active() -> bool:
    """429 の窓の中か（読み取り専用）。"""
    with _throttle_lock:
        until = _cooldown_until
    return until is not None and until - time.monotonic() > 0


def _begin_cooldown() -> None:
    global _cooldown_until
    seconds = _cooldown_seconds()
    with _throttle_lock:
        _cooldown_until = (time.monotonic() + seconds) if seconds > 0 else None


def _http_get(params: dict, timeout: float) -> str:
    """OAI-PMH へ 1 回だけ GET する（窓の検査 + スロットル込み）。"""
    if cooldown_active():
        raise LicenseRateLimitedError("arXiv からアクセスを制限されています")
    _throttle()
    try:
        response = requests.get(_oai_url(), params=params, timeout=timeout)
    except requests.RequestException as exc:
        raise LicenseLookupError("arXiv への接続に失敗しました") from exc
    if response.status_code == RATE_LIMITED_STATUS:
        _begin_cooldown()
        raise LicenseRateLimitedError("arXiv からアクセスを制限されています")
    if response.status_code != 200:
        raise LicenseLookupError("arXiv からの応答を取得できませんでした")
    return response.text


def fetch_license(
    arxiv_ref: str, *, timeout: float = DEFAULT_TIMEOUT_SECONDS
) -> license_core.LicenseFact:
    """論文 1 本のライセンスを arXiv に確かめる（HTTP 1 回）。

    Raises:
        LicenseLookupError: arXiv ID として読めない / 到達・応答・パースの失敗。
        LicenseRateLimitedError: 429（窓の中の呼び出しも含む）。
    """
    arxiv_id = normalize_arxiv_id(arxiv_ref)
    if not arxiv_id:
        raise LicenseLookupError("arXiv の論文として読めない参照です")
    payload = _http_get(
        {
            "verb": "GetRecord",
            "identifier": f"oai:arXiv.org:{arxiv_id}",
            "metadataPrefix": "arXiv",
        },
        timeout,
    )
    try:
        return license_core.parse_oai_record(payload, arxiv_id)
    except license_core.LicenseParseError as exc:
        raise LicenseLookupError(str(exc)) from exc
