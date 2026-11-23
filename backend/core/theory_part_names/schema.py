"""部品の短い名前 — 語彙・上限・キー・事実文の正本（純データ + 純関数）。

設計: ``docs/features/theory_architecture_diagram_design.md`` §12。FastAPI / sqlalchemy / LLM を import しない。

- ``part_key``（§12.2）: モジュール = ``module_key`` / 母線 = ``eq:{equation_id}`` /
  吸い込み口 = ``sink:{出力の式の equation_id を昇順に「,」で連結}``。
- PN3: 名前は素材の言い換えだけ。検査の規則は ``validator.py``。
"""

from __future__ import annotations

from typing import Any, Iterable

from core.candidate_flow import CandidateVocabulary

STATUS_CANDIDATE = "candidate"
STATUS_APPROVED = "approved"
STATUS_DISMISSED = "dismissed"
STATUS_SUPERSEDED = "superseded"
STATUSES: tuple[str, ...] = (STATUS_CANDIDATE, STATUS_APPROVED, STATUS_DISMISSED, STATUS_SUPERSEDED)
LIVE_STATUSES: tuple[str, ...] = (STATUS_CANDIDATE, STATUS_APPROVED)

ORIGIN_AI = "ai"
ORIGIN_TEACHER = "teacher"
ORIGINS: tuple[str, ...] = (ORIGIN_AI, ORIGIN_TEACHER)

KIND_MODULE = "module"
KIND_INNER = "inner"
KIND_BUS = "bus"
KIND_SINK = "sink"
PART_KINDS: tuple[str, ...] = (KIND_MODULE, KIND_INNER, KIND_BUS, KIND_SINK)

#: 名前の上限（文字数）。
NAME_MAX_CHARS = 14
#: 1 回の操作で素材に載せる部品の上限（コード定数・env で緩めない）。
MAX_PARTS_PER_OPERATION = 40
#: 素材の各欄の上限。
HEADLINE_MAX_CHARS = 120
CONTEXT_MAX_CHARS = 300
SYMBOLS_MAX = 8

BUS_KEY_PREFIX = "eq:"
SINK_KEY_PREFIX = "sink:"

VOCAB = CandidateVocabulary(
    candidate=STATUS_CANDIDATE,
    accepted=STATUS_APPROVED,
    dismissed=STATUS_DISMISSED,
    superseded=STATUS_SUPERSEDED,
)

ACTION_APPROVE = "approve"
ACTION_DISMISS = "dismiss"
ACTION_RENAME = "rename"
ACTIONS: tuple[str, ...] = (ACTION_APPROVE, ACTION_DISMISS, ACTION_RENAME)

# --- 事実文 ---------------------------------------------------------------
FACT_NO_PARTS = "名前を付けられる部品がありません（理論モジュールを導出できない、または名前が確定済みです）。"
FACT_NOT_AVAILABLE = "この論文では理論モジュールを導出できないため、名前の候補を作れません。"
FACT_LLM_FAILED = "AI の呼び出しが失敗したため、名前の候補を作れませんでした。既存の名前は変えていません。"
FACT_ALL_DROPPED = "作った名前がすべて機械検査で落ちたため、保存していません。既存の名前は変えていません。"
FACT_NOTHING_NEW = "見送り済みの名前と重なったため、新しい候補はありません。"
FACT_SAVED = "名前の候補を保存しました。教員が確定するまで「AI の候補（未確認）」として表示されます。"
FACT_SAVE_FAILED = "名前の候補を保存できませんでした。"

REASON_UNKNOWN_HANDLE = "素材に無い持ち手です。"
REASON_EMPTY = "名前が空です。"
REASON_TOO_LONG = "名前が {limit} 字を超えています。"
REASON_MULTILINE = "名前に改行が含まれています。"
REASON_INTERNAL_ID = "名前に内部 ID の形が含まれています。"
REASON_UNSUPPORTED_NUMBER = "素材に無い数字が含まれています。"
REASON_SYMBOL_ONLY = "記号だけの名前です。"
REASON_DUPLICATE = "同じ操作で別の部品に同じ名前を付けています。"
REASON_DISMISSED = "見送り済みの名前と同じです。"


def clean_name(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def part_key_for_module(module_key: Any) -> str:
    return str(module_key or "").strip()


def part_key_for_bus(equation_id: Any) -> str:
    return BUS_KEY_PREFIX + str(equation_id or "").strip()


def part_key_for_sink(output_equation_ids: Iterable[Any]) -> str:
    ids = sorted({str(i or "").strip() for i in output_equation_ids if str(i or "").strip()})
    return SINK_KEY_PREFIX + ",".join(ids)


def kind_of_module_level(level: Any) -> str:
    return KIND_INNER if str(level or "") == "inner" else KIND_MODULE
