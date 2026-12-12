"""論文のライセンスの読み書き（``documents`` の 3 列・migration 113）。

設計正本: ``docs/features/paper_license_design.md``。

- 書くのは「確かめた事実」だけ（失敗は書かない）。
- 行を消さない。上書きは「確かめ直した」ときだけで、時刻も一緒に進む。
- 後付けの対象は ``license_checked_at IS NULL`` の行。arXiv ID は ``source_url`` から、
  無ければファイル名からの推定（``arxiv_id_from_filename``。曖昧なら推定しない）。
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

from sqlalchemy import text as sa_text

from core.paper_discovery import license as license_core
from core.paper_discovery.schema import arxiv_id_from_filename, normalize_arxiv_id


def arxiv_id_for_document(source_url: Any, filename: Any, title: Any = None) -> str:
    """論文の行から、ライセンスを問い合わせる arXiv ID を決める（決められなければ空）。"""
    from_url = normalize_arxiv_id(source_url) if source_url else None
    if from_url:
        return from_url
    return arxiv_id_from_filename(filename) or arxiv_id_from_filename(title)


def record(session, document_id: str, fact: license_core.LicenseFact) -> None:
    """確かめた事実を論文の行に残す（commit は呼び出し側）。"""
    session.execute(
        sa_text("""
            UPDATE documents
               SET license_url = :url,
                   license_checked_at = now(),
                   license_arxiv_id = :arxiv_id
             WHERE id = CAST(:document_id AS uuid)
        """),
        {"url": fact.license_url, "arxiv_id": fact.arxiv_id, "document_id": document_id},
    )


def known_for_arxiv_ids(session, arxiv_ids: Iterable[str]) -> dict[str, str]:
    """すでに確かめてある arXiv ID → ライセンスの URL（同じ論文の別の取り込みから写す用）。"""
    ids = sorted({i for i in arxiv_ids if i})
    if not ids:
        return {}
    rows = session.execute(
        sa_text("""
            SELECT DISTINCT ON (license_arxiv_id) license_arxiv_id, COALESCE(license_url, '')
              FROM documents
             WHERE license_checked_at IS NOT NULL
               AND license_arxiv_id = ANY(:ids)
             ORDER BY license_arxiv_id, license_checked_at DESC
        """),
        {"ids": ids},
    ).fetchall()
    return {str(r[0]): str(r[1] or "") for r in rows}


def unchecked_documents(session, *, owner_id: Optional[str], limit: int) -> list[dict]:
    """まだ確かめていない論文（古い順）。``owner_id`` があればその人の論文だけ。

    arXiv ID を決められない行も返す（呼び出し側が「arXiv の論文として読めない」と
    言えるように）。上限は行数で、問い合わせの上限は呼び出し側が別に数える。
    """
    params: dict = {"limit": max(1, int(limit))}
    owner_sql = ""
    if owner_id:
        owner_sql = "AND d.uploaded_by = CAST(:owner_id AS uuid)"
        params["owner_id"] = owner_id
    rows = session.execute(
        sa_text(f"""
            SELECT d.id::text, COALESCE(d.title, ''), COALESCE(d.filename, ''),
                   COALESCE(d.source_url, '')
              FROM documents d
             WHERE d.license_checked_at IS NULL
               AND d.filename IS NOT NULL
               {owner_sql}
             ORDER BY d.created_at ASC, d.id ASC
             LIMIT :limit
        """),
        params,
    ).fetchall()
    out = []
    for r in rows:
        out.append({
            "document_id": str(r[0]),
            "title": str(r[1] or r[2] or ""),
            "arxiv_id": arxiv_id_for_document(r[3], r[2], r[1]),
        })
    return out
