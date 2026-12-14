"""解析済みの論文に、論文の図解のステージ（``visual_explainer``）だけをやり直す。

設計: ``docs/features/paper_visual_explainer_design.md`` §21.4。

解析パイプラインの末尾のステージと同じ ``build_and_store_plates`` を、採用 run の解析結果を素材にして
通す（本体の図 + 「この論文ならではの概念」の図）。新しい run は作らない。

- 対象は採用できる解析結果（完了した run）を持つ論文。
- **教員が承認した図のある論文は飛ばす**（ステージと同じ規則）。倒れるのは候補だけ（PV6）。
- 既に「この論文ならではの概念」の図（freeform）の候補を持つ論文は飛ばす（``--force`` で作り直す）。
- AI を呼ぶ（1 本あたり、本体の図で最大 5 回 + 概念の図で最大 1 + 概念の数 × 2 + 1 回）。
  ``--dry-run`` は対象の一覧だけを出して AI を呼ばない。

使い方（api-server のコンテナの中で）::

    python scripts/backfill_visual_explainer.py --dry-run
    python scripts/backfill_visual_explainer.py --limit 1
    python scripts/backfill_visual_explainer.py --document <document_id>
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _p in (str(BACKEND), str(BACKEND / "src"), str(BACKEND.parent / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from sqlalchemy import text as sa_text  # noqa: E402

from core.postgres import get_session  # noqa: E402

_TARGETS_SQL = """
SELECT d.id::text AS document_id,
       COALESCE(NULLIF(d.title, ''), d.filename, d.source_path) AS title,
       d.uploaded_by::text AS owner_id,
       EXISTS (
           SELECT 1 FROM element_explanations e
           WHERE e.document_id = d.id AND e.role = 'visual_plate' AND e.status = 'approved'
       ) AS has_approved,
       EXISTS (
           SELECT 1 FROM element_explanations e
           WHERE e.document_id = d.id AND e.role = 'visual_plate' AND e.status = 'candidate'
             AND e.evidence->>'plate_type' = 'freeform'
       ) AS has_concept
FROM documents d
WHERE EXISTS (
    SELECT 1 FROM document_analysis_runs r WHERE r.document_id = d.id AND r.status = 'completed'
)
ORDER BY d.created_at, d.id
"""


def _targets() -> list[dict]:
    session = get_session()
    try:
        rows = session.execute(sa_text(_TARGETS_SQL)).fetchall()
        return [dict(r._mapping) for r in rows]
    finally:
        session.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="対象の一覧だけを出す（AI を呼ばない）")
    parser.add_argument("--limit", type=int, default=0, help="処理する本数の上限（0 = すべて）")
    parser.add_argument("--document", action="append", default=[], help="対象の document_id（複数可）")
    parser.add_argument("--force", action="store_true", help="概念の図の候補が既にある論文も作り直す")
    args = parser.parse_args(argv)

    rows = _targets()
    if args.document:
        wanted = set(args.document)
        rows = [r for r in rows if r["document_id"] in wanted]
    todo: list[dict] = []
    for row in rows:
        if row["has_approved"]:
            print(f"skip   {row['document_id']}  承認済みの図がある  {str(row['title'])[:60]}")
        elif row["has_concept"] and not args.force:
            print(f"skip   {row['document_id']}  概念の図の候補が既にある  {str(row['title'])[:60]}")
        else:
            todo.append(row)
    if args.limit > 0:
        todo = todo[: args.limit]
    for row in todo:
        print(f"target {row['document_id']}  {str(row['title'])[:60]}")
    if args.dry_run:
        return 0

    from core.visual_explainer.builder import build_and_store_plates

    failed = 0
    for row in todo:
        started = time.time()
        try:
            out = build_and_store_plates(row["document_id"], user_id=str(row.get("owner_id") or ""))
        except Exception as exc:  # noqa: BLE001 — 1 本の失敗でほかを止めない
            failed += 1
            print(f"error  {row['document_id']}  {exc}")
            continue
        if out.get("status") != "saved":
            failed += 1
        dropped = "; ".join(f"{d.get('title')}: {d.get('reason')}" for d in out.get("dropped") or [])
        print(
            f"{out.get('status'):<6} {row['document_id']}  図 {len(out.get('saved_ids') or [])} 枚  "
            f"照合 {'あり' if out.get('verification_ran') else 'なし'}  {int(time.time() - started)} 秒  {out.get('notice')}"
            + (f"\n       落とした図: {dropped}" if dropped else "")
        )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
