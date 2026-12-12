"""チャンクごとの日本語の要約（検索の鍵）を作って保存する（IK-1191・migration 098）。

英語の論文の節を日本語の言い換えで尋ねると、問いと本文の埋め込みの類似度が無関係な論文と
同じ水準（0.23 前後）になり、採用下限 0.30 に届かない。取り込み時に各チャンクの日本語の要約を
fast tier で作り、その埋め込みを ``chunks.embedding_ja`` に持つ。検索
（``api/services.py::search_chunks_with_metadata``）は本文と要約の類似度の大きい方で並べる。

- 要約は**検索の鍵**であって、AI に渡す本文・出典表示は従来どおり ``chunks.text``。
- 失敗は致命にしない（要約の無いチャンクは本文の埋め込みだけで引く）。
- 段 ``source_summary_ja``（orchestrator）と埋め戻し（``scripts/backfill_chunk_summaries_ja.py``）が
  同じ :func:`summarize_document_chunks` を使う。
- 設定 ``CHUNK_SUMMARY_LANGUAGE``（既定 ``ja``。空文字で無効）。

FastAPI 非 import（開発ルール2）。
"""

from __future__ import annotations

import contextvars
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy import text as sa_text

logger = logging.getLogger(__name__)

#: 使用量の帰属と M 層のモデル解決に使う feature（llm_policy で fast tier に解決する）。
FEATURE = "pipeline:source_summary_ja"

#: 対応する要約の言語。列名が ``summary_ja`` なので、いまは日本語だけ。
SUPPORTED_LANGUAGES = ("ja",)

#: LLM に渡す本文の上限字数（チャンクは通常 1〜3 千字。長い表・付録の暴走を止めるだけ）。
_MAX_INPUT_CHARS = 6000
#: 保存する要約の上限字数（指示は 150〜300 字。超えた分は切る）。
_MAX_SUMMARY_CHARS = 600
#: 1 文書の要約を並行して作る数（fast の 1 呼び出しは数秒。全体の時間を縮めるだけ）。
_DEFAULT_MAX_WORKERS = 4
#: 埋め込み・UPDATE をまとめる件数。
_BATCH_SIZE = 32

_SYSTEM_PROMPT_JA = """あなたは英語の学術論文の一節を、日本語で学ぶ初学者のために要約する係です。
要約は、学習者が日本語で尋ねた問いからこの一節を探し当てるための検索の鍵として使います。

規則:
- 日本語で 150〜300 字。地の文だけで書く（見出し・箇条書き・Markdown・前置きは書かない）。
- この一節が「何を」「どういう手順・基準・条件で」「どういう結果・数値で」述べているかを、初学者の言葉で書く。
- 論文固有の英語の語・記号・手法名は、日本語の言い換えの後に括弧で残す（例: 四段階の学習（Four-phase training）の第 3 段階（Phase 3）、カイラル有効場理論（χEFT））。
- 本文にある数値・閾値・単位は書いてよい。本文に無いことは足さない。
- 参考文献の列・謝辞・数式だけの断片・文の切れ端のように、要約できる中身の無い一節には、要約を書かず NONE とだけ出力する。"""

#: 中身の無い一節に fast が返す印（要約も埋め込みも保存しない = NULL のまま）。
#: 「数式の断片で読み取れない」のような要約はどの日本語の問いにも寄る雑音になる（第 9 周の探り）。
NO_CONTENT_MARKER = "NONE"


@dataclass
class SummaryStats:
    """1 回の要約づくりの結果（段の完了ペイロード・埋め戻しの進捗に使う）。"""

    document_ids: list[str] = field(default_factory=list)
    targets: int = 0
    summarized: int = 0
    failed: int = 0
    skipped_empty: int = 0
    #: 中身の無い一節として NONE が返った数（NULL のまま。再実行ではまた問い合わせる）。
    no_content: int = 0
    #: 問い合わせる前に中身が無いと分かった数（参考文献・謝辞・見出しだけ・切れ端。LLM を呼ばない — IK-1386）。
    skipped_no_content: int = 0
    seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "targets": self.targets,
            "summarized": self.summarized,
            "failed": self.failed,
            "skipped_empty": self.skipped_empty,
            "no_content": self.no_content,
            "skipped_no_content": self.skipped_no_content,
            "seconds": round(self.seconds, 1),
        }


def summary_language() -> str:
    """有効な要約の言語（無効なら空文字）。未対応の値は警告して無効にする。"""
    from core.config import get_settings

    value = (getattr(get_settings(), "chunk_summary_language", "") or "").strip().lower()
    if not value:
        return ""
    if value not in SUPPORTED_LANGUAGES:
        logger.warning(
            "CHUNK_SUMMARY_LANGUAGE=%r is not supported (supported: %s); chunk summaries disabled",
            value, ", ".join(SUPPORTED_LANGUAGES),
        )
        return ""
    return value


def expand_formula_placeholders(text: str, formulas: Any) -> str:
    """チャンクの本文の ``[[FORMULA_N]]`` を、同じチャンクの式（``chunks.formulas``）の LaTeX に戻す。

    要約の材料に占位子のまま渡すと、式の中身が LLM に届かない（IK-1387）。規則は RAG の文脈と同じ
    正本（:func:`core.text_hygiene.resolve_formula_placeholders`）。"""
    from core.text_hygiene import resolve_formula_placeholders

    return resolve_formula_placeholders(text or "", formulas)


#: 要約する中身を持たないブロックの種類（チャンクがこれだけでできているなら問い合わせない）。
_NON_CONTENT_BLOCK_KINDS = frozenset({
    "reference_entry", "back_matter", "section_heading", "subsection_heading",
})
_YEAR_RE = re.compile(r"\b(?:1[89]|20)\d\d[a-z]?\b")
_REFERENCE_SHAPE_RE = re.compile(r"arXiv\s*:|\bdoi\b|\b\d+\s*[-–]\s*\d+\b|\(\s*(?:1[89]|20)\d\d\s*\)")
_ABBREVIATION_RE = re.compile(r"\b[A-Z][a-z]{0,5}\.")
_SENTENCE_END_RE = re.compile(r"[.!?。:：;]\s*$")


def _looks_like_reference(paragraph: str) -> bool:
    if not _YEAR_RE.search(paragraph):
        return False
    return bool(_REFERENCE_SHAPE_RE.search(paragraph)) or len(_ABBREVIATION_RE.findall(paragraph)) >= 2


def summary_skip_reason(text: str, metadata: Any = None) -> str | None:
    """要約の LLM 呼び出しを出さずに済む一節の理由（中身があるなら ``None``）。

    参考文献の列・謝辞・見出しだけ・長いブロックを字数で割った短い切れ端は、問い合わせても
    NONE が返るだけで 1 回分の呼び出しになる（IK-1386）。新しいチャンクはブロックの種類
    （``source_metadata.block_kinds``）で、種類を持たない既存のチャンクは本文の形で決める。"""
    body = (text or "").strip()
    if not body:
        return "empty"
    meta = metadata if isinstance(metadata, dict) else {}
    kinds = meta.get("block_kinds")
    if isinstance(kinds, list) and kinds and {str(k) for k in kinds} <= _NON_CONTENT_BLOCK_KINDS:
        return "non_content_blocks"
    if re.match(r"(?i)acknowledge?ments?\b", body):
        return "acknowledgments"
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    if len(paragraphs) >= 2 and sum(_looks_like_reference(p) for p in paragraphs) >= 0.7 * len(paragraphs):
        return "reference_list"
    words = body.split()
    if ("\n" not in body and len(words) <= 10 and not _SENTENCE_END_RE.search(body)
            and "[[FORMULA_" not in body and "$" not in body):
        section_title = str(meta.get("section_title") or "").strip()
        if not section_title or body.casefold() == section_title.casefold() or len(words) <= 6:
            return "heading_only"
    if meta.get("split_long_block") and len(body) < 300 and not body[:1].isupper():
        return "split_fragment"
    return None


def build_summary_messages(
    text: str, *, section_title: str = "", document_title: str = "", formulas: Any = None
) -> list[dict[str, str]]:
    """1 チャンクの要約を頼む messages を組む（式の占位子は LaTeX に戻す）。"""
    body = expand_formula_placeholders((text or "").strip(), formulas)
    if len(body) > _MAX_INPUT_CHARS:
        body = body[:_MAX_INPUT_CHARS] + " …"
    head: list[str] = []
    if document_title.strip():
        head.append(f"論文: {document_title.strip()}")
    if section_title.strip():
        head.append(f"節: {section_title.strip()}")
    user = ("\n".join(head) + "\n\n" if head else "") + f"一節（英語の原文）:\n{body}\n\n日本語の要約:"
    return [
        {"role": "system", "content": _SYSTEM_PROMPT_JA},
        {"role": "user", "content": user},
    ]


_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")
_LABEL_RE = re.compile(r"^(?:日本語の)?要約\s*[:：]\s*")


def is_no_content(raw: Any) -> bool:
    """fast の出力が「中身の無い一節」の印（NONE）か。"""
    s = _FENCE_RE.sub("", str(raw or "").strip()).strip().strip("「」\"'`*。.").strip()
    return s.upper() == NO_CONTENT_MARKER


def clean_summary(raw: Any) -> str:
    """LLM の出力を 1 段落の要約に整える（空なら空文字。NONE の印は :data:`NO_CONTENT_MARKER`）。"""
    if is_no_content(raw):
        return NO_CONTENT_MARKER
    s = str(raw or "").strip()
    s = _FENCE_RE.sub("", s).strip()
    s = _LABEL_RE.sub("", s).strip()
    s = s.strip("「」\"'")
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > _MAX_SUMMARY_CHARS:
        s = s[:_MAX_SUMMARY_CHARS]
    return s


def _resolve_model() -> tuple[str, str | None]:
    from core.config import get_settings
    from core.llm_policy import resolve_scene_model

    resolved = resolve_scene_model(FEATURE)
    return resolved.model, (resolved.reasoning_effort or get_settings().llm_fast_effort)


def summarize_chunk_text(
    text: str,
    *,
    section_title: str = "",
    document_title: str = "",
    generate: Callable[..., str] | None = None,
    model: str | None = None,
    reasoning_effort: str | None = None,
    formulas: Any = None,
) -> str:
    """1 チャンクの日本語の要約を返す（失敗・空は空文字。例外は投げない）。"""
    if not (text or "").strip():
        return ""
    if generate is None:
        from core.llm import generate_text as generate
    messages = build_summary_messages(
        text, section_title=section_title, document_title=document_title, formulas=formulas
    )
    try:
        raw = generate(messages, model=model, reasoning_effort=reasoning_effort)
    except Exception:  # noqa: BLE001 — 要約の失敗は致命にしない
        logger.warning("chunk summary generation failed", exc_info=True)
        return ""
    return clean_summary(raw)


def select_summary_targets(session, document_id: str, *, only_missing: bool = True) -> list[dict]:
    """要約を作る対象のチャンク（本文の埋め込みがある行。only_missing なら要約の無い行だけ）。"""
    missing_sql = "AND c.summary_ja IS NULL" if only_missing else ""
    rows = session.execute(
        sa_text(f"""
            SELECT c.id::text AS id,
                   c.text,
                   COALESCE(c.source_metadata->>'section_title', '') AS section_title,
                   COALESCE(d.title, '') AS document_title,
                   c.formulas AS formulas,
                   c.source_metadata AS source_metadata
            FROM chunks c
            LEFT JOIN documents d ON d.id = c.document_id
            WHERE c.document_id = CAST(:doc_id AS uuid)
              AND c.embedding IS NOT NULL
              {missing_sql}
            ORDER BY c.chunk_index ASC
        """),
        {"doc_id": document_id},
    ).mappings().all()
    return [dict(r) for r in rows]


def select_documents_missing_summaries(session) -> list[str]:
    """要約の無いチャンクを持つ文書の ID（埋め戻しの ``--all``）。"""
    rows = session.execute(
        sa_text("""
            SELECT DISTINCT c.document_id::text
            FROM chunks c
            WHERE c.summary_ja IS NULL
              AND c.embedding IS NOT NULL
            ORDER BY 1
        """)
    ).fetchall()
    return [str(r[0]) for r in rows]


def persist_summaries(session, updates: list[tuple[str, str, str, list[float]]]) -> int:
    """(chunk_id, 元の本文, 要約, 埋め込み) を保存する。本文が変わった行は書かない。"""
    written = 0
    for chunk_id, original_text, summary, embedding in updates:
        result = session.execute(
            sa_text("""
                UPDATE chunks
                SET summary_ja = :summary,
                    embedding_ja = CAST(:embedding AS vector)
                WHERE id = CAST(:id AS uuid)
                  AND text = :text
            """),
            {"id": chunk_id, "text": original_text, "summary": summary, "embedding": str(list(embedding))},
        )
        written += int(getattr(result, "rowcount", 1) or 0)
    session.commit()
    return written


def summarize_document_chunks(
    document_id: str,
    *,
    only_missing: bool = True,
    session_factory: Callable[[], Any] | None = None,
    generate: Callable[..., str] | None = None,
    embed: Callable[[list[str]], list[list[float]]] | None = None,
    max_workers: int = _DEFAULT_MAX_WORKERS,
    progress: Callable[[int, int], None] | None = None,
    dry_run: bool = False,
) -> SummaryStats:
    """1 文書のチャンクの日本語の要約を作り、埋め込んで保存する。

    バッチ（``_BATCH_SIZE`` 件）ごとに埋め込み・UPDATE・commit するので、途中で止まっても
    次回は要約の無い行から続く。要約・埋め込みの失敗は数えるだけで投げない（DB の失敗は投げる）。
    """
    if session_factory is None:
        from core.postgres import get_session as session_factory
    if embed is None:
        from core.llm import generate_embeddings as embed

    started = time.monotonic()
    stats = SummaryStats(document_ids=[document_id])
    session = session_factory()
    try:
        targets = select_summary_targets(session, document_id, only_missing=only_missing)
        stats.targets = len(targets)
        # 中身の無い一節は問い合わせない（呼び出しを出す前に母集合から外す — IK-1386）。
        kept: list[dict] = []
        for row in targets:
            reason = summary_skip_reason(str(row.get("text") or ""), row.get("source_metadata"))
            if reason and reason != "empty":  # 空の行は従来どおり skipped_empty で数える
                stats.skipped_no_content += 1
            else:
                kept.append(row)
        targets = kept
        # 要約づくり（数分かかり得る）の間、読み取りのトランザクションを開いたままにしない。
        session.commit()
        if dry_run or not targets:
            return stats
        model, effort = _resolve_model()
        done = 0
        for start in range(0, len(targets), _BATCH_SIZE):
            batch = targets[start:start + _BATCH_SIZE]
            summaries = _summarize_batch(batch, generate=generate, model=model, effort=effort, max_workers=max_workers)
            pending: list[tuple[dict, str]] = []
            for row, summary in zip(batch, summaries):
                if not (row.get("text") or "").strip():
                    stats.skipped_empty += 1
                elif summary == NO_CONTENT_MARKER:
                    stats.no_content += 1
                elif summary:
                    pending.append((row, summary))
                else:
                    stats.failed += 1
            if pending:
                try:
                    vectors = embed([s for _, s in pending])
                except Exception:  # noqa: BLE001 — 埋め込みの失敗は致命にしない
                    logger.warning("chunk summary embedding failed for document %s", document_id, exc_info=True)
                    stats.failed += len(pending)
                    vectors = []
                if vectors:
                    updates = [
                        (str(row["id"]), str(row.get("text") or ""), summary, vec)
                        for (row, summary), vec in zip(pending, vectors)
                    ]
                    stats.summarized += persist_summaries(session, updates)
            done += len(batch)
            if progress is not None:
                progress(done, len(targets))
        return stats
    finally:
        stats.seconds = time.monotonic() - started
        session.close()


def _summarize_batch(
    rows: list[dict],
    *,
    generate: Callable[..., str] | None,
    model: str,
    effort: str | None,
    max_workers: int,
) -> list[str]:
    def _one(row: dict) -> str:
        return summarize_chunk_text(
            str(row.get("text") or ""),
            section_title=str(row.get("section_title") or ""),
            document_title=str(row.get("document_title") or ""),
            formulas=row.get("formulas"),
            generate=generate,
            model=model,
            reasoning_effort=effort,
        )

    if max_workers <= 1 or len(rows) <= 1:
        return [_one(r) for r in rows]
    # 使用量の帰属（contextvars）をワーカーへ写す。Context は同時に 1 スレッドでしか
    # 入れないので、呼び出しごとに写しを作る。
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(contextvars.copy_context().run, _one, r) for r in rows]
        return [f.result() for f in futures]
