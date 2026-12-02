"""L層ライブラリ — draft (`library_entries`) / 凍結版 (`library_entry_versions`) の DB ストア。

`core/atlas_store.py` の draft/凍結/楽観ロックパターンを踏襲する。

- draft 編集は ``expected_revision`` 照合の楽観ロック（rowcount != 1 は
  :class:`LibraryConflictError` / 対象行が無ければ :class:`LibraryNotFoundError`）。
- 凍結 (`freeze_entry`) はエントリ全体スナップショットを version として append するのみで、
  取り消しは無い（修正は次版として発行する）。
- 削除 API は無い（P4）。``retire_entry`` / ``restore_entry`` の状態遷移のみ。
- 本モジュールは FastAPI を import しない（core/ 共通ルール）。

セッションは各公開関数が自前で開閉する（呼び出し側はセッション管理を意識しなくてよい）。
"""

from __future__ import annotations

import json
import re
import logging
import uuid
from typing import Any

from sqlalchemy import text as sa_text

from core import revision_store
from core.postgres import get_session

from . import schema

logger = logging.getLogger(__name__)


class LibraryError(Exception):
    """L層ライブラリ操作の基底エラー。"""


class LibraryNotFoundError(LibraryError):
    """指定した entry_id が存在しない。"""


class LibraryConflictError(LibraryError, revision_store.RevisionConflictError):
    """楽観ロック衝突（expected_revision が現在値と不一致）。current_revision に現在値を持つ。"""


class LibraryRetiredError(LibraryError):
    """retired エントリへの draft 更新・凍結（N29: retired は読み取り専用。編集には復元が先）。"""


# ---------------------------------------------------------------------------
# 行 ⇄ dict 変換
# ---------------------------------------------------------------------------

# id は uuid → text にキャストして返す（呼び出し側は常に str の id を扱う）。
_ENTRY_COLUMNS_SQL = """
    id::text, domain_key, entry_type, name, aliases, summary, body,
    exemplar_images, source_component_ids, source_document_ids,
    status, standardization_status, revision, latest_version_no, created_by, updated_by,
    created_at, updated_at,
    review_status, review_note, mapping_justification, candidate_key,
    decided_by::text, decided_at
"""

_SELECT_ENTRY_SQL = f"SELECT {_ENTRY_COLUMNS_SQL} FROM library_entries"

_VERSION_COLUMNS_SQL = """
    id::text, entry_id::text, version_no, content, note, published_by, created_at
"""


def _row_to_entry(row: Any) -> dict:
    entry = schema.LibraryEntry(
        id=str(row[0]),
        domain_key=row[1] or "",
        entry_type=row[2] or "",
        name=row[3] or "",
        aliases=schema.as_list(row[4]),
        summary=row[5] or "",
        body=schema.as_dict(row[6]),
        exemplar_images=schema.as_list(row[7]),
        source_component_ids=schema.as_list(row[8]),
        source_document_ids=schema.as_list(row[9]),
        status=row[10] or "",
        standardization_status=row[11] or schema.STANDARDIZATION_STATUS_UNKNOWN,
        revision=int(row[12] or 1),
        latest_version_no=int(row[13] or 0),
        created_by=row[14],
        updated_by=row[15],
        created_at=row[16].isoformat() if row[16] else "",
        updated_at=row[17].isoformat() if row[17] else "",
        # 概念レジストリのガバナンス列（migration 082）。
        review_status=row[18] or schema.REVIEW_STATUS_CONFIRMED,
        review_note=row[19] or "",
        mapping_justification=row[20],
        candidate_key=row[21],
        decided_by=row[22],
        decided_at=row[23].isoformat() if row[23] else None,
    )
    return entry.to_dict()


def _row_to_version(row: Any) -> dict:
    version = schema.LibraryEntryVersion(
        id=str(row[0]),
        entry_id=str(row[1]),
        version_no=int(row[2] or 0),
        content=schema.as_dict(row[3]),
        note=row[4] or "",
        published_by=row[5],
        created_at=row[6].isoformat() if row[6] else "",
    )
    return version.to_dict()


def _json_param(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _uuid_or_none(value: Any) -> str | None:
    """UUID として解釈できる文字列だけを返す（それ以外は ``None``）。

    ``library_entries.created_by`` は TEXT で、シード取込は ``'bundled_import'`` の
    ような非 UUID を入れる（``core/library/seed.py``）。概念レジストリ側の新表は
    帰属列が UUID なので、非 UUID をそのままキャストすると取込ごと落ちる。
    「誰か分からない」は NULL で正直に残す（偽の帰属を作らない）。
    """
    text = str(value or "").strip()
    if not text:
        return None
    try:
        uuid.UUID(text)
    except (ValueError, AttributeError, TypeError):
        return None
    return text


# ---------------------------------------------------------------------------
# aliases → library_entry_labels の片方向ミラー（概念レジストリ §4.3）
# ---------------------------------------------------------------------------


def mirror_aliases_to_labels(
    session: Any,
    entry_id: str,
    aliases: Any,
    *,
    created_by: str | None = None,
) -> int:
    """``aliases`` JSONB を ``kind='alternate'`` のラベル行へ**片方向**ミラーする。

    呼び出し側（``create_entry`` / ``update_entry``）と**同一トランザクション**で実行する
    こと（編集面 = ``aliases``、読み手 = ラベル表、という二面が食い違わないため）。

    規約（§4.3 / KR7）:

    - ミラーは片方向。ラベル表側で足した別名を ``aliases`` へ書き戻さない。
    - **既存の ``dismissed`` 行は復帰させない**（教員が「この別名は使わない」と判断した
      ものを、本文編集のついでに黙って戻さない）。
    - 行は消さない。``aliases`` から別名が消えても対応するラベル行は残す
      （消したい場合は教員が明示的に見送る = ``registry.dismiss_label``）。
    - 正規化が空になる別名（空白のみ等）と重複はスキップする。

    Returns:
        upsert を試みた別名の件数（0 なら SQL を発行していない）。
    """
    values = schema.as_list(aliases)
    seen: set[str] = set()
    pending: list[tuple[str, str]] = []
    for raw in values:
        text = str(raw or "").strip()
        if not text:
            continue
        normalized = schema.normalize_label(text)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        pending.append((text, normalized))
    if not pending:
        return 0

    for label, normalized in pending:
        session.execute(
            sa_text(
                """
                INSERT INTO library_entry_labels (
                    entry_id, kind, label, normalized_label,
                    mapping_justification, created_by
                ) VALUES (
                    CAST(:entry_id AS uuid), :kind, :label, :normalized_label,
                    :justification, CAST(NULLIF(:created_by, '') AS uuid)
                )
                ON CONFLICT (entry_id, kind, normalized_label) DO UPDATE
                   SET label = EXCLUDED.label,
                       updated_at = now()
                 WHERE library_entry_labels.status = :confirmed
                """
            ),
            {
                "entry_id": entry_id,
                "kind": schema.LABEL_KIND_ALTERNATE,
                "label": label,
                "normalized_label": normalized,
                "justification": schema.JUSTIFICATION_MANUAL,
                "created_by": _uuid_or_none(created_by) or "",
                "confirmed": schema.LABEL_STATUS_CONFIRMED,
            },
        )
    return len(pending)


# ---------------------------------------------------------------------------
# 作成・取得・一覧
# ---------------------------------------------------------------------------


def create_entry(
    *,
    domain_key: str,
    entry_type: str,
    name: str,
    aliases: list[str] | None = None,
    summary: str = "",
    body: dict | None = None,
    exemplar_images: list[dict] | None = None,
    source_component_ids: list[str] | None = None,
    source_document_ids: list[str] | None = None,
    created_by: str | None = None,
    review_status: str = schema.REVIEW_STATUS_CONFIRMED,
    mapping_justification: str | None = schema.JUSTIFICATION_MANUAL,
    candidate_key: str | None = None,
) -> dict:
    """draft エントリを新規作成する（昇格 / 手動作成 / シード取込 / 候補生成の共通経路）。

    既定は「人間が作った確定済みの行」（``review_status='confirmed'`` /
    ``mapping_justification='manual_curation'``）で、既存の呼び出し側は無変更で
    従来どおり動く。**AI 由来の候補**を作る経路（§6.1 / §6.2）は
    ``review_status='candidate'`` と導出の種類（``lexical_match`` 等）を明示的に渡す
    こと（KR2: 候補は凍結できない = パイプライン retrieval にも学習者にも届かない）。

    ``candidate_key``（``schema.build_candidate_key``）を渡すと部分 UNIQUE により
    同じ候補の再提案が同一行に畳まれる。手動作成では ``None`` のまま。

    ``aliases`` は同一トランザクションで ``library_entry_labels``（``alternate``）へ
    片方向ミラーされる（§4.3）。
    """
    if not domain_key:
        raise ValueError("domain_key is required")
    if not schema.is_valid_entry_type(entry_type):
        raise ValueError(f"invalid entry_type: {entry_type!r}")
    if not name:
        raise ValueError("name is required")
    if not schema.is_valid_review_status(review_status):
        raise ValueError(f"invalid review_status: {review_status!r}")
    if mapping_justification is not None and not schema.is_valid_justification(
        mapping_justification
    ):
        raise ValueError(f"invalid mapping_justification: {mapping_justification!r}")

    session = get_session()
    try:
        row = session.execute(
            sa_text(
                f"""
                INSERT INTO library_entries
                    (domain_key, entry_type, name, aliases, summary, body,
                     exemplar_images, source_component_ids, source_document_ids,
                     created_by, updated_by,
                     review_status, mapping_justification, candidate_key)
                VALUES
                    (:domain_key, :entry_type, :name, CAST(:aliases AS jsonb),
                     :summary, CAST(:body AS jsonb), CAST(:exemplar_images AS jsonb),
                     CAST(:source_component_ids AS jsonb), CAST(:source_document_ids AS jsonb),
                     :created_by, :created_by,
                     :review_status, :mapping_justification, :candidate_key)
                RETURNING {_ENTRY_COLUMNS_SQL}
                """
            ),
            {
                "domain_key": domain_key,
                "entry_type": entry_type,
                "name": name,
                "aliases": _json_param(list(aliases or [])),
                "summary": summary or "",
                "body": _json_param(body or {}),
                "exemplar_images": _json_param(list(exemplar_images or [])),
                "source_component_ids": _json_param(list(source_component_ids or [])),
                "source_document_ids": _json_param(list(source_document_ids or [])),
                "created_by": created_by or None,
                "review_status": review_status,
                "mapping_justification": mapping_justification,
                "candidate_key": candidate_key or None,
            },
        ).fetchone()
        entry = _row_to_entry(row)
        # 同一トランザクションでラベル表へミラーする（§4.3。読み手はラベル表を読む）。
        mirror_aliases_to_labels(
            session, entry["id"], entry.get("aliases"), created_by=created_by
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    return entry


def get_entry(entry_id: str) -> dict | None:
    """id でエントリを1件取得する（存在しなければ None）。"""
    session = get_session()
    try:
        row = session.execute(
            sa_text(f"{_SELECT_ENTRY_SQL} WHERE id = CAST(:id AS uuid) LIMIT 1"),
            {"id": entry_id},
        ).fetchone()
    finally:
        session.close()
    return _row_to_entry(row) if row else None


def get_frozen_entry_for_learner(entry_id: str) -> dict | None:
    """学生の画面へ出してよい凍結版の内容を返す（IK-0954）。

    L層の規律「パイプラインが読むのは凍結版だけ」を学生側にも揃える読み口。下書き
    （``library_entries`` の行）はどの教員の保存でも即座に変わり、凍結（レビューの弁）を
    通らずに学生へ届いてしまうため、学生向けの面は**最新の凍結版の content** だけを読む。

    次のいずれかなら ``None``（呼び出し側は共通部品の面ごと出さない — fail-closed）:
    エントリが無い / ``status`` が active でない（retired）/ 凍結版が 1 つも無い。
    戻り値は凍結版の content（name / aliases / summary ほか）に、ガバナンス列の
    ``standardization_status``（下書き編集から書けない列 = 版を持たない）と
    ``version_no`` を足した dict。
    """
    entry = get_entry(entry_id)
    if not entry or str(entry.get("status") or "") != schema.STATUS_ACTIVE:
        return None
    latest = int(entry.get("latest_version_no") or 0)
    if latest <= 0:
        return None
    version = get_version(entry_id, latest)
    if not version:
        return None
    content = dict(version.get("content") or {})
    return {
        "id": str(entry.get("id") or entry_id),
        "name": str(content.get("name") or ""),
        "aliases": list(content.get("aliases") or []),
        "summary": str(content.get("summary") or ""),
        "entry_type": str(content.get("entry_type") or entry.get("entry_type") or ""),
        "standardization_status": str(
            entry.get("standardization_status") or schema.STANDARDIZATION_STATUS_UNKNOWN
        ),
        "version_no": latest,
        # 手法のカード Phase 4（method_cards_design.md §10.3）: 凍結版の body.method_card を additive に
        # 載せる（手法のカードでないエントリは None）。既存の消費者（共通部品の面 component_context）は
        # 個別のキーだけを読むので影響しない。カードの一覧の読み口は core/method_cards/store.py::load_frozen_cards。
        "method_card": (
            (content.get("body") or {}).get("method_card")
            if isinstance(content.get("body"), dict)
            and isinstance((content.get("body") or {}).get("method_card"), dict)
            else None
        ),
    }


def get_entry_by_candidate_key(candidate_key: str) -> dict | None:
    """``candidate_key`` でエントリを1件取得する（無ければ ``None``）。

    候補生成（§6.1 / §6.2）が「この候補は既に提案済みか／既に見送られているか」を
    確かめるための読み口。``dismissed`` の行もそのまま返す — 呼び出し側が
    「見送られた候補は再提案しない」（LS3 と同じ規則）を判断できるようにするため。
    """
    key = str(candidate_key or "").strip()
    if not key:
        return None
    session = get_session()
    try:
        row = session.execute(
            sa_text(f"{_SELECT_ENTRY_SQL} WHERE candidate_key = :candidate_key LIMIT 1"),
            {"candidate_key": key},
        ).fetchone()
    finally:
        session.close()
    return _row_to_entry(row) if row else None


_LATEX_COMMAND_RE = re.compile(r"\\[A-Za-z]")


def _has_latex_command(q: Any) -> bool:
    return bool(_LATEX_COMMAND_RE.search(str(q or "")))


def latex_search_pattern(q: Any) -> str:
    """検索語を式の字句区切り（``equation_skeleton`` の字句）に通し、空白なしの LIKE パターンにする。

    式らしい検索語（命令・括弧・添字・上付きのいずれかを含む）だけを対象にし、それ以外は空文字
    （通常の名前検索だけを使う）。LIKE の特殊字（``%`` ``_``）と ``!`` は ``!`` で逃がす。
    """
    import unicodedata

    from .equation_skeleton import _tokenize

    text = unicodedata.normalize("NFKC", str(q or "").strip())
    if not text or not re.search(r"[\\(){}^_]", text):
        return ""
    # 添字・上付きの波括弧は書き方の違いでしかないので落とす（``^3`` と ``^{3}`` を同じにする）。
    joined = "".join(t for t in _tokenize(text) if t not in ("{", "}"))
    if not joined:
        return ""
    escaped = joined.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


def list_entries(
    *,
    domain_key: str | None = None,
    entry_type: str | None = None,
    q: str | None = None,
    include_retired: bool = False,
    include_candidates: bool = False,
) -> list[dict]:
    """エントリ一覧（既定は status='active' かつ review_status='confirmed' のみ）。

    ``q`` は name/aliases/summary の部分一致。``include_candidates=True`` で
    ``candidate`` / ``dismissed``（= 教員がまだ確定していない・見送った候補）も返す
    （既定が confirmed のみ、が後方互換の側 — §4.2）。
    """
    if entry_type is not None and not schema.is_valid_entry_type(entry_type):
        raise ValueError(f"invalid entry_type: {entry_type!r}")

    conditions: list[str] = []
    params: dict[str, Any] = {}
    if not include_retired:
        conditions.append("status = 'active'")
    if not include_candidates:
        conditions.append("review_status = :confirmed_review")
        params["confirmed_review"] = schema.REVIEW_STATUS_CONFIRMED
    if domain_key:
        conditions.append("domain_key = :domain_key")
        params["domain_key"] = domain_key
    if entry_type:
        conditions.append("entry_type = :entry_type")
        params["entry_type"] = entry_type
    if q:
        # P3-R7: ラベル表（別名・隠しラベル）も検索対象にする。ラベル側は
        # **正規化の完全一致**だけを使う（部分一致は `SM` が `cosmological` に当たる
        # F-7 の再発源）。`hidden` ラベル（OCR ノイズ・旧表記）は検索には当たるが、
        # 一覧に出るのはエントリ行なので表示テキストには現れない = SKOS hiddenLabel。
        # IK-1217: 式・記号の検索は、検索語と保存された式の両方を骨格と同じ字句区切りに通し、
        # 空白を除いた形で突き合わせる（``\mu(a,k)`` で ``\mu ( a , k )`` に当たる）。LaTeX の
        # 命令を含む検索語は大文字小文字を区別する（``\Pi`` を ``\pi`` に当てない）。
        latex_pattern = latex_search_pattern(q)
        text_match = (
            "(name ILIKE :q OR aliases::text ILIKE :q OR summary ILIKE :q)"
            if not latex_pattern or not _has_latex_command(q)
            else "FALSE"
        )
        latex_match = (
            " OR regexp_replace(name || ' ' || COALESCE(summary, '') || ' '"
            " || COALESCE(body->>'matched_form_latex', ''), '[[:space:]{}]+', '', 'g')"
            " LIKE :q_latex ESCAPE '!'"
            if latex_pattern
            else ""
        )
        conditions.append(
            f"({text_match}{latex_match}"
            " OR EXISTS (SELECT 1 FROM library_entry_labels lbl"
            "             WHERE lbl.entry_id = library_entries.id"
            "               AND lbl.status = :label_confirmed"
            "               AND lbl.normalized_label = :q_normalized))"
        )
        params["q"] = f"%{q}%"
        if latex_pattern:
            params["q_latex"] = latex_pattern
        params["label_confirmed"] = schema.LABEL_STATUS_CONFIRMED
        params["q_normalized"] = schema.normalize_label(q)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    session = get_session()
    try:
        rows = session.execute(
            sa_text(f"{_SELECT_ENTRY_SQL} {where} ORDER BY domain_key, entry_type, name"),
            params,
        ).fetchall()
    finally:
        session.close()
    return [_row_to_entry(row) for row in rows]


# ---------------------------------------------------------------------------
# draft 更新（楽観ロック）
# ---------------------------------------------------------------------------


def update_entry(entry_id: str, *, expected_revision: int, updated_by: str | None = None, **fields: Any) -> dict:
    """draft をホワイトリストフィールドのみ更新する（楽観ロック）。

    raises:
        ValueError — ホワイトリスト外のフィールド指定 / フィールド未指定 / name を空にする更新
        LibraryNotFoundError — entry_id が存在しない
        LibraryRetiredError — エントリが retired（読み取り専用。編集には restore が先。N29）
        LibraryConflictError — expected_revision が現在値と不一致（current_revision を持つ）
    """
    unknown = set(fields) - set(schema.UPDATABLE_FIELDS)
    if unknown:
        raise ValueError(f"non-updatable fields: {sorted(unknown)}")
    if not fields:
        raise ValueError("no fields to update")
    if "name" in fields and not fields["name"]:
        raise ValueError("name cannot be empty")

    set_clauses: list[str] = []
    params: dict[str, Any] = {
        "id": entry_id,
        "expected_revision": int(expected_revision),
        "updated_by": updated_by or None,
    }
    for key, value in fields.items():
        if key in schema.JSON_FIELDS:
            set_clauses.append(f"{key} = CAST(:{key} AS jsonb)")
            params[key] = _json_param(value)
        else:
            set_clauses.append(f"{key} = :{key}")
            params[key] = value
    set_sql = ", ".join(set_clauses)

    session = get_session()
    try:
        # N29: retired は読み取り専用（履歴・provenance の保全対象）。draft 更新の前に
        # 現在 status を確認し、retired なら楽観ロックに進まず明示エラーにする
        # （restore してから編集する、が正規の経路）。
        current = session.execute(
            sa_text(f"{_SELECT_ENTRY_SQL} WHERE id = CAST(:id AS uuid) LIMIT 1"),
            {"id": entry_id},
        ).fetchone()
        if current is None:
            raise LibraryNotFoundError(f"library entry not found: {entry_id}")
        # _ENTRY_COLUMNS_SQL の並びで status は index 10（_row_to_entry と同じ規約）。
        if str(current[10] or "") == schema.STATUS_RETIRED:
            raise LibraryRetiredError(
                "retired のエントリは編集できません。復元してから編集してください"
            )
        result = revision_store.update_with_revision_lock(
            session,
            update_sql=f"""
                UPDATE library_entries
                   SET {set_sql},
                       revision = revision + 1,
                       updated_by = :updated_by,
                       updated_at = now()
                 WHERE id = CAST(:id AS uuid) AND revision = :expected_revision
                RETURNING {_ENTRY_COLUMNS_SQL}
                """,
            update_params=params,
            select_sql="SELECT revision FROM library_entries WHERE id = CAST(:id AS uuid) LIMIT 1",
            select_params={"id": entry_id},
            conflict_exc=LibraryConflictError,
            conflict_message="library entry has been updated by someone else",
            not_found_exc=LibraryNotFoundError,
            not_found_message=f"library entry not found: {entry_id}",
            revision_default=1,
        )
        row = result.fetchone()
        updated = _row_to_entry(row)
        if "aliases" in fields:
            # 編集面（aliases）を触ったときだけラベル表へミラーする（§4.3・同一トランザクション）。
            mirror_aliases_to_labels(
                session, updated["id"], updated.get("aliases"), created_by=updated_by
            )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    return updated


# ---------------------------------------------------------------------------
# 凍結（版発行）
# ---------------------------------------------------------------------------


def freeze_entry(
    entry_id: str,
    *,
    published_by: str | None = None,
    note: str | None = None,
    embed_fn: Any = None,
) -> dict:
    """draft を凍結し新しい version を append する（凍結は取り消さない。§6-3）。

    embedding の計算は ``embed_fn(text) -> list[float]`` が渡されればそれを使い、
    無ければ ``core.llm.generate_embeddings`` を遅延 import して使う（1件呼び）。
    embedding が計算できなくても凍結自体は失敗させない
    （NULL embedding で凍結し、戻り値の ``embedding_status`` に 'failed' を記録する）。

    raises:
        LibraryNotFoundError — entry_id が存在しない
        LibraryRetiredError — エントリが retired（読み取り専用。凍結には restore が先。N29）
    """
    session = get_session()
    try:
        row = session.execute(
            sa_text(f"{_SELECT_ENTRY_SQL} WHERE id = CAST(:id AS uuid) LIMIT 1"),
            {"id": entry_id},
        ).fetchone()
        if row is None:
            raise LibraryNotFoundError(f"library entry not found: {entry_id}")
        entry = _row_to_entry(row)
        # N29: retired は読み取り専用。retired のまま新版を発行できると retrieval 除外
        # （status='active' フィルタ）と版履歴の意味が食い違うため、restore を先に要求する。
        if entry["status"] == schema.STATUS_RETIRED:
            raise LibraryRetiredError(
                "retired のエントリは凍結できません。復元してから凍結してください"
            )
        # KR2: 確定は人間。未確定（candidate）・見送り（dismissed）の概念は凍結できない。
        # 凍結版はパイプラインの retrieval・学習者に届く面なので、ここが「AI 由来の概念が
        # 教員確定を通らずに届く」経路を構造的に塞ぐ唯一の弁である。
        if entry["review_status"] != schema.REVIEW_STATUS_CONFIRMED:
            raise LibraryConflictError(
                "確定していない概念は凍結できません。先に確定してください"
            )
        version_no = int(entry["latest_version_no"]) + 1
        content = entry

        embedding_vector: list[float] | None = None
        embedding_status = "ok"
        text_for_embedding = schema.embedding_source_text(entry)
        if text_for_embedding:
            try:
                if embed_fn is not None:
                    embedding_vector = embed_fn(text_for_embedding)
                else:
                    from core.llm import generate_embeddings

                    vectors = generate_embeddings([text_for_embedding])
                    embedding_vector = vectors[0] if vectors else None
            except Exception:  # noqa: BLE001 — embedding 失敗は凍結を止めない
                logger.warning(
                    "library entry embedding failed for %s; freezing without embedding",
                    entry_id,
                    exc_info=True,
                )
                embedding_vector = None
                embedding_status = "failed"
        else:
            # name/summary/body すら空の縮退ケース（通常は create_entry / update_entry の
            # 必須チェックにより発生しない）。実際の計算失敗ではないため区別する。
            embedding_status = "skipped"

        version_row = session.execute(
            sa_text(
                """
                INSERT INTO library_entry_versions
                    (entry_id, version_no, content, embedding, note, published_by)
                VALUES
                    (CAST(:entry_id AS uuid), :version_no, CAST(:content AS jsonb),
                     :embedding, :note, :published_by)
                RETURNING id::text, version_no, created_at
                """
            ),
            {
                "entry_id": entry_id,
                "version_no": version_no,
                "content": _json_param(content),
                "embedding": str(embedding_vector) if embedding_vector is not None else None,
                "note": note or "",
                "published_by": published_by or None,
            },
        ).fetchone()

        session.execute(
            sa_text(
                """
                UPDATE library_entries
                   SET latest_version_no = :version_no, updated_at = now()
                 WHERE id = CAST(:id AS uuid)
                """
            ),
            {"version_no": version_no, "id": entry_id},
        )
        session.commit()
    except LibraryNotFoundError:
        session.rollback()
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    return {
        "id": version_row[0],
        "entry_id": entry_id,
        "version_no": int(version_row[1]),
        "content": content,
        "note": note or "",
        "published_by": published_by or None,
        "created_at": version_row[2].isoformat() if version_row[2] else "",
        "embedding_status": embedding_status,
    }


# ---------------------------------------------------------------------------
# 分野の付け替え（IK-1212） — ガバナンス列。draft 本文編集とは別経路・revision は進めない
# ---------------------------------------------------------------------------


def set_domain_key(entry_id: str, domain_key: str, *, updated_by: str | None = None) -> tuple[dict, str]:
    """エントリの分野を付け替える（教員の明示操作だけ・監査は呼び出し側）。

    Returns:
        ``(更新後のエントリ, 前の分野キー)``。
    Raises:
        LibraryNotFoundError / LibraryRetiredError / ValueError（空の分野）。
    """
    key = str(domain_key or "").strip()
    if not key:
        raise ValueError("分野を選んでください。")
    session = get_session()
    try:
        current = session.execute(
            sa_text(f"{_SELECT_ENTRY_SQL} WHERE id = CAST(:id AS uuid) LIMIT 1"),
            {"id": entry_id},
        ).fetchone()
        if current is None:
            raise LibraryNotFoundError(f"library entry not found: {entry_id}")
        before = _row_to_entry(current)
        if before.get("status") == schema.STATUS_RETIRED:
            raise LibraryRetiredError(
                "retired のエントリは編集できません。復元してから編集してください"
            )
        row = session.execute(
            sa_text(
                f"""
                UPDATE library_entries
                   SET domain_key = :domain_key, updated_by = :updated_by, updated_at = now()
                 WHERE id = CAST(:id AS uuid)
                RETURNING {_ENTRY_COLUMNS_SQL}
                """
            ),
            {"id": entry_id, "domain_key": key, "updated_by": updated_by or None},
        ).fetchone()
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    return _row_to_entry(row), str(before.get("domain_key") or "")


# ---------------------------------------------------------------------------
# 状態遷移（retire / restore） — 削除 API は無い（P4）
# ---------------------------------------------------------------------------


def _set_status(entry_id: str, status: str, *, updated_by: str | None) -> tuple[dict, str]:
    """status を遷移させ、``(更新後 entry, 遷移前 status)`` を返す。

    監査記録（routes/library.py）が遷移前の実状態を事実どおり記帳できるよう、
    UPDATE 前に現在行を読んで遷移前 status を確定する（既に目的の status だった
    冪等呼び出しでも old_status をハードコードせず事実を返す）。
    """
    session = get_session()
    try:
        current = session.execute(
            sa_text(f"{_SELECT_ENTRY_SQL} WHERE id = CAST(:id AS uuid) LIMIT 1"),
            {"id": entry_id},
        ).fetchone()
        if current is None:
            session.rollback()
            raise LibraryNotFoundError(f"library entry not found: {entry_id}")
        # _ENTRY_COLUMNS_SQL の並びで status は index 10（_row_to_entry と同じ規約）。
        previous_status = str(current[10] or "")
        row = session.execute(
            sa_text(
                f"""
                UPDATE library_entries
                   SET status = :status, updated_by = :updated_by, updated_at = now()
                 WHERE id = CAST(:id AS uuid)
                RETURNING {_ENTRY_COLUMNS_SQL}
                """
            ),
            {"status": status, "updated_by": updated_by or None, "id": entry_id},
        ).fetchone()
        if row is None:
            session.rollback()
            raise LibraryNotFoundError(f"library entry not found: {entry_id}")
        session.commit()
    except LibraryNotFoundError:
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    return _row_to_entry(row), previous_status


def retire_entry(entry_id: str, updated_by: str | None = None) -> tuple[dict, str]:
    """status を 'retired' に遷移する（行削除はしない）。``(entry, 遷移前 status)`` を返す。"""
    return _set_status(entry_id, schema.STATUS_RETIRED, updated_by=updated_by)


def restore_entry(entry_id: str, updated_by: str | None = None) -> tuple[dict, str]:
    """status を 'active' に戻す。``(entry, 遷移前 status)`` を返す。"""
    return _set_status(entry_id, schema.STATUS_ACTIVE, updated_by=updated_by)


# ---------------------------------------------------------------------------
# 版履歴
# ---------------------------------------------------------------------------


def list_versions(entry_id: str) -> list[dict]:
    """凍結版履歴を新しい順で返す（embedding は返さない）。"""
    session = get_session()
    try:
        rows = session.execute(
            sa_text(
                f"""
                SELECT {_VERSION_COLUMNS_SQL}
                  FROM library_entry_versions
                 WHERE entry_id = CAST(:entry_id AS uuid)
                 ORDER BY version_no DESC
                """
            ),
            {"entry_id": entry_id},
        ).fetchall()
    finally:
        session.close()
    return [_row_to_version(row) for row in rows]


def get_version(entry_id: str, version_no: int) -> dict | None:
    """特定版を1件取得する（embedding は返さない）。"""
    session = get_session()
    try:
        row = session.execute(
            sa_text(
                f"""
                SELECT {_VERSION_COLUMNS_SQL}
                  FROM library_entry_versions
                 WHERE entry_id = CAST(:entry_id AS uuid) AND version_no = :version_no
                 LIMIT 1
                """
            ),
            {"entry_id": entry_id, "version_no": int(version_no)},
        ).fetchone()
    finally:
        session.close()
    return _row_to_version(row) if row else None


# ---------------------------------------------------------------------------
# ダッシュボード集計
# ---------------------------------------------------------------------------


def domain_summary() -> list[dict]:
    """domain_key ごとの entry 数・凍結済み数・retired 数のサマリ。"""
    session = get_session()
    try:
        rows = session.execute(
            sa_text(
                """
                SELECT domain_key,
                       count(*) FILTER (WHERE status = 'active') AS entry_count,
                       count(*) FILTER (WHERE status = 'active' AND latest_version_no > 0) AS frozen_count,
                       count(*) FILTER (WHERE status = 'retired') AS retired_count
                  FROM library_entries
                 GROUP BY domain_key
                 ORDER BY domain_key
                """
            )
        ).fetchall()
    finally:
        session.close()
    return [
        {
            "domain_key": row[0],
            "entry_count": int(row[1] or 0),
            "frozen_count": int(row[2] or 0),
            "retired_count": int(row[3] or 0),
        }
        for row in rows
    ]
