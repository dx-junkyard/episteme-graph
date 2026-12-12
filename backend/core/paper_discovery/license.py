"""論文のライセンス — 語彙・URL からの読み取り・OAI-PMH 応答のパース（純関数）。

設計正本: ``docs/features/paper_license_design.md``（LC-1〜LC-7）。

保存するのは arXiv が返したライセンスの URL だけ（migration 113）。種別のキー・日本語の
名前・再配布についての 1 文は、URL から**読み時に**ここで導く。語彙を足しても保存済みの
行を書き換えなくてよい。

このモジュールは FastAPI / sqlalchemy / requests / LLM を import しない。HTTP は
``license_client``、DB は ``license_store`` が持つ。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from core import label_vocab

# ---------------------------------------------------------------------------
# 語彙
# ---------------------------------------------------------------------------

KEY_UNCHECKED = "unchecked"
KEY_NOT_STATED = "not_stated"
KEY_OTHER = "other"
KEY_ARXIV_NONEXCLUSIVE = "arxiv_nonexclusive"
KEY_ARXIV_ASSUMED = "arxiv_assumed"

#: ライセンスのキー（表示名の正本は ``label_vocab.PAPER_LICENSE_LABELS``）。
LICENSE_KEYS = (
    "cc_by", "cc_by_sa", "cc_by_nc", "cc_by_nc_sa", "cc_by_nd", "cc_by_nc_nd", "cc0",
    KEY_ARXIV_NONEXCLUSIVE, KEY_ARXIV_ASSUMED, KEY_OTHER, KEY_NOT_STATED, KEY_UNCHECKED,
)

REDISTRIBUTION_ALLOWED = "allowed"
REDISTRIBUTION_CONDITIONAL = "allowed_with_conditions"
REDISTRIBUTION_NOT_ALLOWED = "not_allowed"
REDISTRIBUTION_UNKNOWN = "unknown"

#: キー → 外への再配布について条文が言っていること。知らないもの・未確認は ``unknown``
#: （= 再配布できるとは言わない。慎重な側に倒す）。
_REDISTRIBUTION = {
    "cc0": REDISTRIBUTION_ALLOWED,
    "cc_by": REDISTRIBUTION_CONDITIONAL,
    "cc_by_sa": REDISTRIBUTION_CONDITIONAL,
    "cc_by_nc": REDISTRIBUTION_CONDITIONAL,
    "cc_by_nc_sa": REDISTRIBUTION_CONDITIONAL,
    "cc_by_nd": REDISTRIBUTION_CONDITIONAL,
    "cc_by_nc_nd": REDISTRIBUTION_CONDITIONAL,
    KEY_ARXIV_NONEXCLUSIVE: REDISTRIBUTION_NOT_ALLOWED,
    KEY_ARXIV_ASSUMED: REDISTRIBUTION_NOT_ALLOWED,
    KEY_NOT_STATED: REDISTRIBUTION_NOT_ALLOWED,
    KEY_OTHER: REDISTRIBUTION_UNKNOWN,
    KEY_UNCHECKED: REDISTRIBUTION_UNKNOWN,
}

_CC_RE = re.compile(
    r"^https?://creativecommons\.org/licenses/(by(?:-nc)?(?:-sa|-nd)?)/(\d+(?:\.\d+)?)/?",
    re.IGNORECASE,
)
_CC0_RE = re.compile(r"^https?://creativecommons\.org/publicdomain/zero/(\d+(?:\.\d+)?)/?", re.IGNORECASE)
_ARXIV_RE = re.compile(r"^https?://arxiv\.org/licenses/([a-z0-9-]+)/", re.IGNORECASE)

#: 保存する URL の長さの上限（外から来た文字列をそのまま無制限に持たない）。
MAX_LICENSE_URL_CHARS = 300


def clean_license_url(value: Any) -> str:
    """arXiv が返したライセンスの URL を保存用に整える（http(s) 以外・長すぎは空）。"""
    if not isinstance(value, str):
        return ""
    url = value.strip()
    if not url or len(url) > MAX_LICENSE_URL_CHARS:
        return ""
    if not re.match(r"^https?://[^\s<>\"']+$", url):
        return ""
    return url


def license_key(url: Any, *, checked: bool = True) -> str:
    """ライセンスの URL からキーを導く。

    ``checked=False``（まだ確かめていない）は URL を見ずに ``unchecked``。
    確かめたが URL が空なら ``not_stated``、知らない URL は ``other``。
    """
    if not checked:
        return KEY_UNCHECKED
    cleaned = clean_license_url(url)
    if not cleaned:
        return KEY_NOT_STATED
    match = _CC_RE.match(cleaned)
    if match:
        return "cc_" + match.group(1).lower().replace("-", "_")
    if _CC0_RE.match(cleaned):
        return "cc0"
    match = _ARXIV_RE.match(cleaned)
    if match:
        name = match.group(1).lower()
        if name.startswith("nonexclusive-distrib"):
            return KEY_ARXIV_NONEXCLUSIVE
        if name.startswith("assumed"):
            return KEY_ARXIV_ASSUMED
    return KEY_OTHER


def license_version(url: Any) -> str:
    """CC ライセンスの版（``4.0`` など）。無ければ空。"""
    cleaned = clean_license_url(url)
    match = _CC_RE.match(cleaned) or _CC0_RE.match(cleaned)
    if not match:
        return ""
    return match.group(match.lastindex or 1)


def license_label(url: Any, *, checked: bool = True) -> str:
    """表示名（CC は版を添える: ``CC BY 4.0``）。"""
    key = license_key(url, checked=checked)
    label = label_vocab.PAPER_LICENSE_LABELS[key]
    version = license_version(url) if checked else ""
    if version and key.startswith("cc_"):
        return f"{label} {version}"
    return label


def redistribution(key: str) -> str:
    return _REDISTRIBUTION.get(key, REDISTRIBUTION_UNKNOWN)


def _iso(value: Any) -> Optional[str]:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def license_dto(url: Any, checked_at: Any) -> dict:
    """論文の行（``license_url`` / ``license_checked_at``）から画面・束に出す形を作る。

    キーは固定の 7 つ。未確認でも必ず返す（「未確認」も事実として見せる）。
    """
    checked = checked_at is not None and checked_at != ""
    key = license_key(url, checked=checked)
    redist = redistribution(key)
    return {
        "key": key,
        "label": license_label(url, checked=checked),
        "url": clean_license_url(url) if checked else "",
        "terms_note": label_vocab.PAPER_LICENSE_TERMS_NOTES[key],
        "redistribution": redist,
        "redistribution_label": label_vocab.PAPER_LICENSE_REDISTRIBUTION_LABELS[redist],
        "checked_at": _iso(checked_at) if checked else None,
    }


# ---------------------------------------------------------------------------
# OAI-PMH（metadataPrefix=arXiv）の応答
# ---------------------------------------------------------------------------

_OAI_NS = "http://www.openarchives.org/OAI/2.0/"
_ARXIV_OAI_NS = "http://arxiv.org/OAI/arXiv/"


class LicenseParseError(Exception):
    """応答を読めなかった（XML でない・記録が無い）。"""


@dataclass(frozen=True)
class LicenseFact:
    """arXiv が論文 1 本について返したライセンスの事実。"""

    #: 問い合わせた arXiv ID（version 抜き）。
    arxiv_id: str
    #: arXiv が返した URL（逐語）。記録に記載が無ければ空文字。
    license_url: str


def parse_oai_record(payload: str, arxiv_id: str) -> LicenseFact:
    """GetRecord の応答からライセンスを読む。

    Raises:
        LicenseParseError: XML として読めない / OAI のエラー応答 / 記録が無い。
            **「記載なし」と取り違えない** — 記録を読めたときだけ事実を返す。
    """
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise LicenseParseError("arXiv の応答を読めませんでした") from exc
    if root.find(f"{{{_OAI_NS}}}error") is not None:
        raise LicenseParseError("arXiv にこの論文の記録がありません")
    record = root.find(f".//{{{_ARXIV_OAI_NS}}}arXiv")
    if record is None:
        raise LicenseParseError("arXiv の応答に論文の記録がありません")
    node = record.find(f"{{{_ARXIV_OAI_NS}}}license")
    url = clean_license_url(node.text if node is not None else "")
    return LicenseFact(arxiv_id=arxiv_id, license_url=url)
