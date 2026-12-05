"""既存のチャンクに日本語の要約（検索の鍵）と、その埋め込みを埋め戻す CLI（IK-1191・migration 098）。

取り込みの段 ``source_summary_ja`` と同じ :func:`core.document_pipeline.chunk_summary.summarize_document_chunks`
を使う。対象は ``chunks.summary_ja IS NULL`` かつ本文の埋め込みがある行だけ（再実行は残りから続く）。

使い方（api-server コンテナの中。``backend/scripts/`` はイメージに入らないので docker cp する）:
    docker cp backend/scripts/backfill_chunk_summaries_ja.py <api-server>:/tmp/
    docker exec <api-server> python /tmp/backfill_chunk_summaries_ja.py --all
    docker exec <api-server> python /tmp/backfill_chunk_summaries_ja.py --document-id <uuid> [--document-id <uuid> ...]
    ... --dry-run   # 対象の件数だけ数える（LLM・埋め込みを呼ばない）

ローカルでは ``cd backend && python -m scripts.backfill_chunk_summaries_ja --all``。
``CHUNK_SUMMARY_LANGUAGE`` が空（無効）なら何もしない。
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

if "/app" not in sys.path:  # docker cp で /tmp から動かすとき（イメージの PYTHONPATH は /app:/app/src）
    sys.path.insert(0, "/app")

from core.document_pipeline.chunk_summary import (  # noqa: E402
    FEATURE,
    select_documents_missing_summaries,
    summarize_document_chunks,
    summary_language,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("backfill_chunk_summaries_ja")


def _target_documents(args, session_factory) -> list[str]:
    if args.document_id:
        return list(dict.fromkeys(args.document_id))
    session = session_factory()
    try:
        return select_documents_missing_summaries(session)
    finally:
        session.close()


def run(args, *, session_factory=None, summarize=summarize_document_chunks) -> dict:
    if session_factory is None:
        from core.postgres import get_session as session_factory

    totals = {"documents": 0, "targets": 0, "summarized": 0, "failed": 0, "skipped_empty": 0, "no_content": 0}
    language = summary_language()
    if not language:
        logger.warning("CHUNK_SUMMARY_LANGUAGE is empty or unsupported; nothing to do")
        return totals
    documents = _target_documents(args, session_factory)
    logger.info("documents to process: %d (dry_run=%s)", len(documents), args.dry_run)
    started = time.monotonic()
    for n, document_id in enumerate(documents, 1):
        def _progress(done: int, total: int, _doc=document_id, _n=n) -> None:
            logger.info("  [%d/%d] %s: %d/%d chunks", _n, len(documents), _doc, done, total)

        stats = summarize(
            document_id,
            only_missing=True,
            session_factory=session_factory,
            progress=_progress,
            dry_run=args.dry_run,
        )
        totals["documents"] += 1
        for key in ("targets", "summarized", "failed", "skipped_empty", "no_content"):
            totals[key] += getattr(stats, key)
        logger.info("[%d/%d] %s: %s", n, len(documents), document_id, stats.as_dict())
    totals["seconds"] = round(time.monotonic() - started, 1)
    logger.info("done: %s", totals)
    return totals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="チャンクの日本語の要約の埋め戻し（要約の無い行だけ）")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--document-id", action="append", default=[], help="対象の document_id（繰り返し可）")
    target.add_argument("--all", action="store_true", help="要約の無いチャンクを持つ全文書")
    parser.add_argument("--dry-run", action="store_true", help="対象の件数だけ数える")
    args = parser.parse_args(argv)

    from core.llm_usage.context import usage_context

    with usage_context(FEATURE):
        totals = run(args)
    return 0 if not totals.get("failed") else 1


if __name__ == "__main__":
    sys.exit(main())
