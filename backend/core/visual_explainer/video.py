"""論文の図解 — 音声解説つきの動画（表 ``document_plate_videos``・migration 100）。

設計: ``docs/features/paper_visual_explainer_design.md`` §17.4・§17.5。

- 1 論文に動画 1 本（派生キャッシュ。作り直しは ``ON CONFLICT … DO UPDATE`` で上書き）。
- **配信は ``ready`` かつ ``content_hash`` が「いまの承認済みの図の列」から計算した値と一致するときだけ**
  （無効化を入口ごとに書かず、読むたびに突き合わせる — ``stale-derivative-served`` への歯止め）。
- ``rendering`` のまま 15 分を超えた行は、読むときに ``failed``（中断）として扱う。作り直せる。
- 失敗は ``failed`` と事実文で残す（成功と区別する）。

行を消す文は書かない（教材の物理削除は FK の CASCADE と ``_purge_document``）。
FastAPI を import しない。
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from core.visual_explainer import store

logger = logging.getLogger(__name__)

STATUS_RENDERING = "rendering"
STATUS_READY = "ready"
STATUS_FAILED = "failed"
#: まだ行が無い（DB の語彙ではない — 読み出しの返り値だけ）。
STATUS_NONE = "none"
VIDEO_STATUSES = (STATUS_RENDERING, STATUS_READY, STATUS_FAILED)

#: ``rendering`` のまま中断とみなすまでの分。
RENDERING_TIMEOUT_MINUTES = 15
VIDEO_CONTENT_TYPE = "video/mp4"
VIDEO_WIDTH = 1280
VIDEO_HEIGHT = 720
FALLBACK_LANGUAGE = "ja"

# --- 教員向けの事実文（数値・内部情報を入れない） ---
NOTICE_INTERRUPTED = "動画の作成が途中で止まりました。もう一度作ってください。"
NOTICE_NO_PLATES = "承認済みの図が無いため、動画を作れませんでした。"
NOTICE_AUDIO_FAILED = "図の読み上げ音声を作れなかったため、動画を作れませんでした。"
NOTICE_RENDERER_NOT_CONFIGURED = "動画の描画環境が設定されていないため、動画を作れませんでした。"
NOTICE_RENDERER_UNREACHABLE = "動画の描画環境に接続できなかったため、動画を作れませんでした。"
NOTICE_RENDER_FAILED = "動画の描画に失敗しました。時間をおいてもう一度試してください。"
NOTICE_CHANGED_DURING = "動画を作っている間に図が変わったため、この動画は保存していません。もう一度作ってください。"
NOTICE_SAVE_FAILED = "動画を保存できませんでした。もう一度作ってください。"
NOTICE_FAILED = "動画を作れませんでした。時間をおいてもう一度試してください。"
#: 演出の AI 呼び出しが失敗し、強調なしで作った。
NOTICE_DEGRADED = "どこを強調するかを決められなかったため、強調なしの動画を作りました。"

__all__ = [
    "FALLBACK_LANGUAGE",
    "NOTICE_AUDIO_FAILED",
    "NOTICE_CHANGED_DURING",
    "NOTICE_DEGRADED",
    "NOTICE_FAILED",
    "NOTICE_INTERRUPTED",
    "NOTICE_NO_PLATES",
    "NOTICE_RENDERER_NOT_CONFIGURED",
    "NOTICE_RENDERER_UNREACHABLE",
    "NOTICE_RENDER_FAILED",
    "NOTICE_SAVE_FAILED",
    "RENDERING_TIMEOUT_MINUTES",
    "STATUS_FAILED",
    "STATUS_NONE",
    "STATUS_READY",
    "STATUS_RENDERING",
    "VIDEO_CONTENT_TYPE",
    "VIDEO_STATUSES",
    "begin_render",
    "content_hash",
    "get_ready_video",
    "get_video_for_teacher",
    "has_ready_video",
    "mark_failed",
    "mark_ready",
    "read_state",
    "run_video_job",
]


def _sa_text(sql: str):
    from sqlalchemy import text as sa_text

    return sa_text(sql)


def _evidence(row: Any) -> dict:
    ev = row.get("evidence") if isinstance(row, dict) else None
    return ev if isinstance(ev, dict) else {}


def _narration(row: dict) -> str:
    value = _evidence(row).get("narration")
    return value if isinstance(value, str) else ""


# ---------------------------------------------------------------------------
# 純関数
# ---------------------------------------------------------------------------


def content_hash(approved_rows: list[dict]) -> str:
    """動画に入れる図の列（行 ID・原稿のハッシュ・順）の sha256（hex）。空の列は空文字。"""
    rows = [r for r in approved_rows or [] if isinstance(r, dict) and r.get("id")]
    if not rows:
        return ""
    ordered = sorted(rows, key=lambda r: (store.plate_order(r), str(r.get("created_at") or "")))
    material = [
        [str(r.get("id")), store.narration_hash(_narration(r)), store.plate_order(r)] for r in ordered
    ]
    return hashlib.sha256(json.dumps(material, ensure_ascii=False).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 読み出し
# ---------------------------------------------------------------------------


def read_state(session: Any, document_id: str, approved_rows: list[dict]) -> dict:
    """動画の状態（教員の確認画面向け）。

    ``{status: none|rendering|ready|failed, stale: bool, degraded: bool, notice: str, has_video: bool}``。
    ``rendering`` のまま 15 分を超えた行は ``failed`` + 中断の事実文。``stale`` は ready だが
    いまの承認済みの図とハッシュが合わない。
    """
    row = session.execute(
        _sa_text(
            f"""
            SELECT status, content_hash, degraded, notice,
                   (video_data IS NOT NULL) AS has_video,
                   (started_at < now() - interval '{RENDERING_TIMEOUT_MINUTES} minutes') AS expired
            FROM document_plate_videos
            WHERE document_id = CAST(:did AS uuid)
            """
        ),
        {"did": str(document_id)},
    ).fetchone()
    if not row:
        return {"status": STATUS_NONE, "stale": False, "degraded": False, "notice": "", "has_video": False}
    status, stored_hash, degraded, notice, has_video, expired = (
        row[0], row[1], row[2], row[3], row[4], row[5]
    )
    status = str(status or "")
    notice = str(notice or "")
    if status == STATUS_RENDERING and expired:
        return {
            "status": STATUS_FAILED,
            "stale": False,
            "degraded": False,
            "notice": NOTICE_INTERRUPTED,
            "has_video": False,
        }
    if status not in VIDEO_STATUSES:
        return {"status": STATUS_NONE, "stale": False, "degraded": False, "notice": "", "has_video": False}
    ready = status == STATUS_READY and bool(has_video)
    stale = ready and str(stored_hash or "") != content_hash(approved_rows)
    return {
        "status": status,
        "stale": stale,
        "degraded": bool(degraded) if ready else False,
        "notice": notice,
        "has_video": ready,
    }


def get_ready_video(session: Any, document_id: str, approved_rows: list[dict]) -> bytes | None:
    """学習者への配信: ``ready`` かつハッシュがいまの承認済みの図と一致するときだけ MP4 を返す。"""
    current = content_hash(approved_rows)
    if not current:
        return None
    row = session.execute(
        _sa_text(
            """
            SELECT video_data, content_hash
            FROM document_plate_videos
            WHERE document_id = CAST(:did AS uuid) AND status = 'ready' AND content_hash = :hash
            """
        ),
        {"did": str(document_id), "hash": current},
    ).fetchone()
    if not row or not row[0] or str(row[1] or "") != current:
        return None
    return bytes(row[0])


def has_ready_video(session: Any, document_id: str, approved_rows: list[dict]) -> bool:
    """配信できる動画が在るか（BYTEA を読まない軽い問い合わせ）。"""
    current = content_hash(approved_rows)
    if not current:
        return False
    row = session.execute(
        _sa_text(
            """
            SELECT content_hash
            FROM document_plate_videos
            WHERE document_id = CAST(:did AS uuid) AND status = 'ready'
              AND video_data IS NOT NULL AND content_hash = :hash
            """
        ),
        {"did": str(document_id), "hash": current},
    ).fetchone()
    return bool(row) and str(row[0] or "") == current


def get_video_for_teacher(session: Any, document_id: str) -> bytes | None:
    """教員の試写: ``ready`` なら図が変わっていても（stale でも）返す。"""
    row = session.execute(
        _sa_text(
            """
            SELECT video_data
            FROM document_plate_videos
            WHERE document_id = CAST(:did AS uuid) AND status = 'ready'
            """
        ),
        {"did": str(document_id)},
    ).fetchone()
    if not row or not row[0]:
        return None
    return bytes(row[0])


# ---------------------------------------------------------------------------
# 書き込み（commit は呼び出し側）
# ---------------------------------------------------------------------------


def begin_render(
    session: Any, document_id: str, *, content_hash: str, language: str, created_by: str
) -> Any:
    """行を ``rendering`` にする（古い動画は消して上書き）。

    作成中（15 分以内）の行があれば書かずに None を返す（呼び出し側は 409）。書いたら
    その行の ``started_at``（後の ``mark_*`` が自分の作成分だけを書き換えるための印）を返す。
    """
    row = session.execute(
        _sa_text(
            f"""
            INSERT INTO document_plate_videos
                (document_id, status, content_hash, language, direction, video_data, duration_ms,
                 degraded, notice, created_by, started_at, finished_at)
            VALUES
                (CAST(:did AS uuid), 'rendering', :hash, :language, '{{}}'::jsonb, NULL, NULL,
                 FALSE, '', :created_by, now(), NULL)
            ON CONFLICT (document_id) DO UPDATE SET
                status = 'rendering',
                content_hash = EXCLUDED.content_hash,
                language = EXCLUDED.language,
                direction = '{{}}'::jsonb,
                video_data = NULL,
                duration_ms = NULL,
                degraded = FALSE,
                notice = '',
                created_by = EXCLUDED.created_by,
                started_at = now(),
                finished_at = NULL
            WHERE document_plate_videos.status <> 'rendering'
               OR document_plate_videos.started_at < now() - interval '{RENDERING_TIMEOUT_MINUTES} minutes'
            RETURNING started_at
            """
        ),
        {
            "did": str(document_id),
            "hash": str(content_hash or ""),
            "language": str(language or FALLBACK_LANGUAGE),
            "created_by": str(created_by or ""),
        },
    ).fetchone()
    if not row:
        return None
    return row[0]


def mark_ready(
    session: Any,
    document_id: str,
    *,
    content_hash: str,
    direction: dict,
    video_bytes: bytes,
    duration_ms: int,
    degraded: bool,
    notice: str = "",
    started_at: Any = None,
) -> bool:
    """作成中の行を ``ready`` にする。``started_at`` を渡すと、その作成分の行だけを書き換える。"""
    guard = " AND started_at = :started_at" if started_at is not None else ""
    params = {
        "did": str(document_id),
        "hash": str(content_hash or ""),
        "direction": json.dumps(direction or {}, ensure_ascii=False),
        "video": video_bytes,
        "duration": int(duration_ms or 0),
        "degraded": bool(degraded),
        "notice": str(notice or ""),
    }
    if started_at is not None:
        params["started_at"] = started_at
    result = session.execute(
        _sa_text(
            f"""
            UPDATE document_plate_videos SET
                status = 'ready', content_hash = :hash, direction = CAST(:direction AS jsonb),
                video_data = :video, duration_ms = :duration, degraded = :degraded,
                notice = :notice, finished_at = now()
            WHERE document_id = CAST(:did AS uuid) AND status = 'rendering'{guard}
            """
        ),
        params,
    )
    return bool(getattr(result, "rowcount", 0))


def mark_failed(
    session: Any,
    document_id: str,
    *,
    notice: str,
    direction: dict | None = None,
    degraded: bool = False,
    started_at: Any = None,
) -> bool:
    """作成中の行を ``failed`` と事実文にする（動画本体は持たない）。"""
    guard = " AND started_at = :started_at" if started_at is not None else ""
    params = {
        "did": str(document_id),
        "notice": str(notice or NOTICE_FAILED),
        "direction": json.dumps(direction or {}, ensure_ascii=False),
        "degraded": bool(degraded),
    }
    if started_at is not None:
        params["started_at"] = started_at
    result = session.execute(
        _sa_text(
            f"""
            UPDATE document_plate_videos SET
                status = 'failed', notice = :notice, direction = CAST(:direction AS jsonb),
                degraded = :degraded, video_data = NULL, duration_ms = NULL, finished_at = now()
            WHERE document_id = CAST(:did AS uuid) AND status = 'rendering'{guard}
            """
        ),
        params,
    )
    return bool(getattr(result, "rowcount", 0))


# ---------------------------------------------------------------------------
# 裏スレッドの本体
# ---------------------------------------------------------------------------


def _rollback(session: Any) -> None:
    try:
        session.rollback()
    except Exception:  # noqa: BLE001
        pass


def _document_title(session: Any, document_id: str) -> str:
    try:
        row = session.execute(
            _sa_text("SELECT title, source_path FROM documents WHERE id = CAST(:did AS uuid)"),
            {"did": str(document_id)},
        ).fetchone()
    except Exception:  # noqa: BLE001
        logger.debug("visual explainer video: title lookup failed document=%s", document_id, exc_info=True)
        _rollback(session)
        return ""
    if not row:
        return ""
    return str(row[0] or row[1] or "")


def _language(rows: list[dict]) -> str:
    for row in rows:
        value = _evidence(row).get("language")
        if isinstance(value, str) and value.strip() in ("ja", "en"):
            return value.strip()
    return FALLBACK_LANGUAGE


def _fail(session: Any, document_id: str, notice: str, *, started_at: Any, direction=None, degraded=False) -> None:
    try:
        _rollback(session)
        mark_failed(
            session, document_id, notice=notice, direction=direction, degraded=degraded, started_at=started_at
        )
        session.commit()
    except Exception:  # noqa: BLE001
        logger.warning("visual explainer video: mark_failed failed document=%s", document_id, exc_info=True)
        _rollback(session)


def _ensure_audio(session: Any, rows: list[dict], *, user_id: str) -> bool:
    """音声の無い図の読み上げを作る（既存キャッシュを先に見る）。1 枚でも作れなければ False。"""
    from core.visual_explainer import audio

    for row in rows:
        if not _narration(row).strip():
            continue
        cached = audio.get_cached_audio(session, row)
        _rollback(session)  # 合成（分単位）の間、読み取りのトランザクションを開いたままにしない
        if cached is not None:
            continue
        result = audio.generate_and_store(session, row, user_id=user_id)
        if not isinstance(result, dict) or not result.get("generated"):
            _rollback(session)
            return False
        session.commit()
    return True


def _render_payload(session: Any, rows: list[dict], direction: dict, *, title: str, language: str) -> dict:
    from core.display_projection import project_for_learner
    from core.visual_explainer import audio, projection

    audio_by_id: dict[str, str] = {}
    for row in rows:
        cached = audio.get_cached_audio(session, row) if _narration(row).strip() else None
        audio_by_id[str(row.get("id"))] = cached["audio_base64"] if cached else ""
    _rollback(session)
    projected = projection.project_plates_for_learner(
        rows, audio_flags={pid: bool(b64) for pid, b64 in audio_by_id.items()}
    )
    by_id = {str(p.get("plate_id")): p for p in projected}
    beats_by_id = {
        str(p.get("plate_id")): p.get("beats") or [] for p in (direction or {}).get("plates") or []
    }
    plates: list[dict] = []
    for row in rows:
        plate_id = str(row.get("id"))
        plate = by_id.get(plate_id)
        if plate is None:
            continue
        plates.append(
            {
                "plate": project_for_learner(plate),
                "beats": beats_by_id.get(plate_id, []),
                "audio_base64": audio_by_id.get(plate_id, ""),
            }
        )
    return {
        "title": title,
        "language": language,
        "width": VIDEO_WIDTH,
        "height": VIDEO_HEIGHT,
        "plates": plates,
    }


def _render_failure_notice(error: str) -> str:
    from core.visual_explainer import render_client

    if error.startswith(render_client.ERROR_NOT_CONFIGURED):
        return NOTICE_RENDERER_NOT_CONFIGURED
    if error.startswith(render_client.ERROR_UNREACHABLE):
        return NOTICE_RENDERER_UNREACHABLE
    return NOTICE_RENDER_FAILED


def run_video_job(document_id: str, *, user_id: str, started_at: Any = None) -> None:
    """動画を作る裏スレッドの本体（教員の明示操作から起動）。例外を外に出さない。

    ①承認済みの図を読む ②音声の無い図の読み上げを作る ③演出を 1 コールで作る ④描画コンテナへ
    ⑤成功なら ``ready``。どこで失敗しても ``failed`` と事実文。作っている間に図が変わった
    （開始時と保存直前の ``content_hash`` が違う）なら ``failed``。
    """
    from core.postgres import get_session
    from core.visual_explainer import direction as direction_mod
    from core.visual_explainer import render_client

    doc_id = str(document_id or "")
    session = None
    direction: dict | None = None
    degraded = False
    try:
        session = get_session()
        rows = store.approved_plates_for_document(session, doc_id)
        _rollback(session)
        if not rows:
            _fail(session, doc_id, NOTICE_NO_PLATES, started_at=started_at)
            return
        initial_hash = content_hash(rows)
        language = _language(rows)
        title = _document_title(session, doc_id)
        _rollback(session)

        try:
            audio_ok = _ensure_audio(session, rows, user_id=user_id)
        except Exception:  # noqa: BLE001 — TtsFatalError を含む
            logger.warning("visual explainer video: audio failed document=%s", doc_id, exc_info=True)
            audio_ok = False
        if not audio_ok:
            _fail(session, doc_id, NOTICE_AUDIO_FAILED, started_at=started_at)
            return

        direction, degraded = direction_mod.build_direction(rows, user_id=user_id, document_id=doc_id)
        payload = _render_payload(session, rows, direction, title=title, language=language)
        result = render_client.render_client_from_settings().render(payload)
        if not result.get("ok") or not result.get("video_bytes"):
            _fail(
                session,
                doc_id,
                _render_failure_notice(str(result.get("error") or "")),
                started_at=started_at,
                direction=direction,
                degraded=degraded,
            )
            return

        current_rows = store.approved_plates_for_document(session, doc_id)
        if content_hash(current_rows) != initial_hash:
            _fail(session, doc_id, NOTICE_CHANGED_DURING, started_at=started_at, direction=direction, degraded=degraded)
            return
        written = mark_ready(
            session,
            doc_id,
            content_hash=initial_hash,
            direction=direction,
            video_bytes=result["video_bytes"],
            duration_ms=int(result.get("duration_ms") or 0),
            degraded=degraded,
            notice=NOTICE_DEGRADED if degraded else "",
            started_at=started_at,
        )
        session.commit()
        if not written:
            logger.info("visual explainer video: row no longer rendering document=%s", doc_id)
    except Exception:  # noqa: BLE001 — 裏スレッドの例外は外に出さない
        logger.warning("visual explainer video: job failed document=%s", doc_id, exc_info=True)
        if session is not None:
            _fail(session, doc_id, NOTICE_FAILED, started_at=started_at, direction=direction, degraded=degraded)
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
