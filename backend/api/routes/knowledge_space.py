"""知識の空間 — 研究の面を読む人向けの API（``docs/features/knowledge_space_design.md`` §4）。

- ``GET /api/admin/knowledge-space/neighborhood?node={ref}``  1 つの点と 1 つ先（と予告）。
  参照の形が違う・点が無い・論文が読めない は同じ 404。
- ``GET /api/admin/knowledge-space/search?q={text}``  決定論の検索（非LLM・8 件まで）。空・200 字超は 422。
- ``POST /api/admin/knowledge-space/talk``  行き先を持ち手で選ぶ対話（§4.3・KS8）。1 往復 = LLM 1 コール。
  検査（422 / 404）の後に日次の上限を消費（超過は 429・数の無い事実文）。失敗は ``degraded`` の 200。
  履歴は ``window_history`` を通すだけで保存しない。

読み取り専用（書き込み・保存・埋め込み呼び出しなし = KS1。LLM を呼ぶのは talk の 1 本だけ）。権能は ``research.read``
（``core/route_capabilities.py`` に宣言・判定は ``_require_teacher`` が表を引く）。論文の可視性は
``list_research_visible_document_ids``（論文単位で開ける論文。コース経由の開示を含めない — 第 1 周 B1）を
route の ``visible_document_ids`` 1 か所で引き、core の読み取りに ``allowed_document_ids=`` で渡す（KS3）。
ルーター自身が ``/api/admin`` プレフィックスを持ち、``main.py`` から直接 include する（Tier 3-17c）。
教員向けの表示投影は ``TeacherDisplayRoute``（DP7）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from dependencies import _require_teacher
from display_route import TeacherDisplayRoute
from quota import consume_daily_quota
from services import list_research_visible_document_ids

from core.config import get_settings
from core.llm import generate_conversation_turn
from core.llm_worker.chat_turn import build_turn_messages, spoken_variant, structured_turn
from core.llm_worker.cost_gate import CostGate
from core.llm_worker.history import window_history

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["knowledge-space"], route_class=TeacherDisplayRoute)

NOT_FOUND_DETAIL = "この点は見つかりません。"
UNAVAILABLE_DETAIL = "知識の空間を読み込めませんでした。時間をおいて開き直してください。"
QUERY_DETAIL = "探す言葉を 1〜200 字で入れてください。"
TALK_MESSAGE_DETAIL = "尋ねる文を 1〜600 字で入れてください。"
TALK_LIMIT_DETAIL = "きょうの対話の上限に達しました。明日もう一度お試しください。検索はこのまま使えます。"
TALK_MODE_DETAIL = "response_mode は text か spoken を指定してください。"

#: 要求の ``response_mode`` の語彙（音声対話の設計書 §6.1）。
TALK_RESPONSE_MODES = ("text", "spoken")
#: 要求の ``read_as`` の語彙（空 = 指定なし）。
TALK_READ_AS = ("", "guide")
TALK_READ_AS_DETAIL = "read_as は guide だけを指定できます。"
#: 要求の ``view.focus_group`` の上限（字）。
TALK_VIEW_MAX_CHARS = 400

#: 対話の日次上限（本人キー。プロセスローカルの in-memory カウンタ）。
_talk_gate = CostGate()


def visible_document_ids(current_user: dict) -> set[str]:
    """本人が論文単位で開ける論文の ID（読めなければ空集合 = 何も見えない）。

    行き先（グラフレビュー等の ``_ensure_document_viewable``）と同じ範囲にそろえる。コース経由
    （公開テンプレート・受講・コースの共有のソース）だけで見える論文は空間に出さない（第 1 周 B1）。
    """
    try:
        return {str(d).lower() for d in list_research_visible_document_ids(str(current_user.get("id") or "")) or ()}
    except Exception:  # noqa: BLE001
        logger.warning("knowledge_space: visibility lookup failed", exc_info=True)
        return set()


def load_index(allowed_document_ids: set[str]) -> dict:
    """読める論文の中で索引を組む（talk からも使う間接層。テストはこれを差し替える）。"""
    from core.knowledge_space import builder, sources
    from core.postgres import get_session

    session = get_session()
    try:
        material = sources.load_space_material(session, allowed_document_ids=allowed_document_ids)
    finally:
        session.close()
    return builder.build_index(material)


def index_for_user(current_user: dict) -> dict:
    """``current_user`` の読める論文で組んだ索引。読み込みに失敗したら 503（事実文）。"""
    try:
        return load_index(visible_document_ids(current_user))
    except Exception:  # noqa: BLE001
        logger.warning("knowledge_space: failed to load index", exc_info=True)
        raise HTTPException(status_code=503, detail=UNAVAILABLE_DETAIL)


def resolve_center(node: str, current_user: dict) -> tuple[dict, str]:
    """参照を検査して ``(index, ref)`` を返す。形が違う・読めない論文・無い点は同じ 404。"""
    from core.knowledge_space import schema

    parsed = schema.parse_ref(node)
    if parsed is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND_DETAIL)
    kind, parts = parsed
    if kind == schema.REF_PAPER:
        visible = visible_document_ids(current_user)
        if parts[0] not in visible:
            raise HTTPException(status_code=404, detail=NOT_FOUND_DETAIL)
        ref = schema.paper_ref(parts[0])
    elif kind == schema.REF_ENTRY:
        ref = schema.entry_ref(parts[0])
    else:
        ref = schema.field_ref(*parts)
    index = index_for_user(current_user)
    if ref not in (index.get("nodes") or {}):
        raise HTTPException(status_code=404, detail=NOT_FOUND_DETAIL)
    return index, ref


def _add_hidden_papers_fact(dto: dict, ref: str, current_user: dict) -> None:
    """攻略の型に立っているとき、開けない論文に確定した読み取りがあれば事実の 1 行を足す（Q1 の裁定・設計書 §13.6）。

    題も数も出さず、点にもしない・濃さにも数えない。判定と文は攻略の型の層の正本
    （``readings_store.confirmed_outside_exists`` / ``schema.FACT_HIDDEN_PAPERS``）をそのまま使う。読めなければ足さない。
    """
    from core.knowledge_space import schema

    center = dto.get("center") if isinstance(dto, dict) else None
    if not isinstance(center, dict) or center.get("type") != schema.TYPE_STRATEGY:
        return
    parsed = schema.parse_ref(ref)
    if not parsed or parsed[0] != schema.REF_ENTRY:
        return
    try:
        from core.attack_patterns import readings_store, schema as attack_schema
        from core.postgres import get_session

        session = get_session()
        try:
            hidden = readings_store.confirmed_outside_exists(
                session, visible_document_ids=visible_document_ids(current_user), strategy_entry_id=parsed[1][0])
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 事実の 1 行が出ないだけ（fail-soft）
        logger.warning("knowledge_space: hidden papers check failed", exc_info=True)
        return
    if hidden:
        center.setdefault("facts", []).append(attack_schema.FACT_HIDDEN_PAPERS)


@router.get("/knowledge-space/neighborhood", response_model=None)
def get_knowledge_space_neighborhood(
    node: str = Query(..., min_length=1, max_length=400),
    from_: str | None = Query(None, alias="from", max_length=400),
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """1 つの点と、その 1 つ先（まとまりごと）と、2 つ先の予告（§4.1）。

    ``from`` = 来た元の論文（``paper:{id}``・任意）。中心も論文なら ``shared_with_origin`` を足す（第 2 周 X7）。
    形が違う・論文でない・読めない・索引に無い ``from`` は ``node`` と同じ 404。
    """
    from core.knowledge_space import builder, schema

    index, ref = resolve_center(node, current_user)
    origin = None
    if from_ is not None and str(from_).strip():
        parsed = schema.parse_ref(from_)
        if parsed is None or parsed[0] != schema.REF_PAPER:
            raise HTTPException(status_code=404, detail=NOT_FOUND_DETAIL)
        origin = schema.paper_ref(parsed[1][0])
        if origin not in (index.get("nodes") or {}):
            raise HTTPException(status_code=404, detail=NOT_FOUND_DETAIL)
    dto = builder.build_neighborhood(index, ref, origin=origin)
    if dto is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND_DETAIL)
    _add_hidden_papers_fact(dto, ref, current_user)
    return dto


@router.get("/knowledge-space/search", response_model=None)
def search_knowledge_space(
    q: str = Query(""),
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """名前・別名・1 行の説明・論文の題に対する決定論の検索（§4.2）。"""
    from core.knowledge_space import schema, search

    text = str(q or "").strip()
    if not text or len(text) > schema.QUERY_MAX_CHARS:
        raise HTTPException(status_code=422, detail=QUERY_DETAIL)
    return search.search(index_for_user(current_user), text)


class TalkRequest(BaseModel):
    node: str = Field(..., min_length=1, max_length=400)
    message: str = ""
    history: list[dict] = Field(default_factory=list, max_length=200)
    #: 通ってきた場所の参照（古い順。サーバは新しい方から 8 個まで・索引に無いものは捨てる）。
    trail: list[str] = Field(default_factory=list, max_length=50)
    #: ``text``（既定）/ ``spoken``（読み上げ用の文 ``spoken`` を同じ 1 コールで受ける）。それ以外は 422。
    response_mode: str = "text"
    #: 画面の表示状態（``focus_group`` = いま図で広げているまとまりの key だけを読む）。
    view: dict = Field(default_factory=dict)
    #: 読み違いの訂正（``guide`` だけ。空 = 指定なし — 音声対話の設計書 §5.1）。
    read_as: str = ""


#: 読み上げ用の派生スキーマ（出力モデルごとに 1 回だけ作る）。
_SPOKEN_MODELS: dict = {}


def _spoken_model(output_model):
    model = _SPOKEN_MODELS.get(output_model)
    if model is None:
        model = spoken_variant(output_model)
        _SPOKEN_MODELS[output_model] = model
    return model


def _talk_view(view: dict) -> dict:
    """``view`` から ``focus_group`` だけを取り出す（文字列以外は捨て、上限で切る）。"""
    value = (view or {}).get("focus_group") if isinstance(view, dict) else None
    if not isinstance(value, str) or not value.strip():
        return {}
    return {"focus_group": value.strip()[:TALK_VIEW_MAX_CHARS]}


def _talk_turn(user_id: str):
    """core の ``run_talk`` に渡す 1 往復（共通骨格 ``structured_turn`` で 1 回だけ呼ぶ — KV5）。

    ``spoken=True`` のときは同じ 1 コールの出力に ``spoken`` を足した派生スキーマを使い、読み上げの契約を
    ヘッダ末尾に足す（text 経路の LLM 入力・スキーマは変えない）。
    """
    from core import llm_policy
    from core.knowledge_space import talk

    def turn(*, header, grounding_text, message, prior_messages, output_model, degraded_reply, stance_label,
             spoken=False, spoken_contract=""):
        messages = build_turn_messages(
            prior_messages, message, header=header, grounding_text=grounding_text, inject="current_user",
            spoken=bool(spoken), spoken_contract=spoken_contract,
        )
        return structured_turn(
            messages,
            _spoken_model(output_model) if spoken else output_model,
            feature=talk.FEATURE_TALK,
            degraded_reply=degraded_reply,
            model=lambda: llm_policy.resolve_scene_model(talk.FEATURE_TALK).model,
            user_id=user_id or None,
            spoken=bool(spoken),
            # 空の spoken はそのまま渡し、reply への置き換えと持ち手の除去は core（talk）が行う。
            spoken_resolver=lambda raw, _reply: str(raw or ""),
            stance_label=stance_label,
            empty_reply_fallback=None,
            call=generate_conversation_turn,
            log_label="knowledge_space talk",
        )

    return turn


@router.post("/knowledge-space/talk", response_model=None)
def talk_knowledge_space(
    body: TalkRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """行き先を持ち手で選ぶ対話（§4.3）。保存しない・1 往復 = LLM 1 コール。"""
    from core.knowledge_space import talk

    message = str(body.message or "").strip()
    if not message or len(message) > talk.MESSAGE_MAX_CHARS:
        raise HTTPException(status_code=422, detail=TALK_MESSAGE_DETAIL)
    if body.response_mode not in TALK_RESPONSE_MODES:
        raise HTTPException(status_code=422, detail=TALK_MODE_DETAIL)
    if body.read_as not in TALK_READ_AS:
        raise HTTPException(status_code=422, detail=TALK_READ_AS_DETAIL)
    index, ref = resolve_center(body.node, current_user)
    user_id = str(current_user.get("id") or "")
    # 上限の消費は 422 / 404 の検査の後（拒否された要求を数えない）。
    consume_daily_quota(
        _talk_gate,
        user_id=user_id,
        limit=int(getattr(get_settings(), "knowledge_space_talk_max_calls_per_day", 120) or 0),
        message=TALK_LIMIT_DETAIL,
    )
    prior = window_history(
        body.history,
        max_messages=talk.HISTORY_MAX_MESSAGES,
        max_chars=talk.HISTORY_MAX_CHARS,
        current_message=message,
    )
    return talk.run_talk(index, ref, message, prior_messages=prior, turn=_talk_turn(user_id),
                         trail=[str(t or "")[:400] for t in body.trail],
                         view=_talk_view(body.view), response_mode=body.response_mode,
                         read_as=body.read_as)
