"""IK-1191: 取り込み時のチャンクごとの日本語の要約（検索の鍵）と、それを使う検索。

- migration 098 / init.sql の列と HNSW 索引
- 段 source_summary_ja（source_embedding の直後・設定で無効・失敗は非致命・resume）
- 要約づくり（要約の無い行だけ・本文が変わった行には書かない・失敗を数える）
- 埋め戻し CLI（要約の無い行を持つ文書だけ・--dry-run）
（検索の側は test_chunk_summary_search_ik1191.py）

外部 DB・LLM への実接続は行わない。
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_API_DIR = str(Path(__file__).resolve().parents[1] / "api")
if _API_DIR not in sys.path:
    sys.path.insert(0, _API_DIR)

from core.document_pipeline import chunk_summary
from core.document_pipeline import orchestrator

_BACKEND = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# スキーマ
# ---------------------------------------------------------------------------


class TestSchema:
    def test_migration_098_adds_columns_and_index_idempotently(self):
        sql = (_BACKEND / "db" / "098_chunk_summary_ja.sql").read_text(encoding="utf-8")
        assert "ALTER TABLE chunks ADD COLUMN IF NOT EXISTS summary_ja TEXT" in sql
        assert "ALTER TABLE chunks ADD COLUMN IF NOT EXISTS embedding_ja vector(3072)" in sql
        assert "CREATE INDEX IF NOT EXISTS idx_chunks_embedding_ja" in sql
        assert "(embedding_ja::halfvec(3072)) halfvec_cosine_ops" in sql

    def test_init_sql_declares_columns_but_not_index(self):
        sql = (_BACKEND / "db" / "init.sql").read_text(encoding="utf-8")
        assert "summary_ja      TEXT" in sql
        assert "embedding_ja    vector(3072)" in sql
        # 既存 DB では CREATE TABLE が no-op なので、索引は 098 にだけ置く（init.sql で作ると列が無く落ちる）。
        assert "CREATE INDEX IF NOT EXISTS idx_chunks_embedding_ja" not in sql

    def test_reingest_update_clears_summary_when_text_changes(self):
        src = (_BACKEND / "core" / "document_pipeline" / "persistence.py").read_text(encoding="utf-8")
        assert "summary_ja = CASE WHEN text IS DISTINCT FROM :text THEN NULL ELSE summary_ja END" in src
        assert "embedding_ja = CASE WHEN text IS DISTINCT FROM :text THEN NULL ELSE embedding_ja END" in src


# ---------------------------------------------------------------------------
# 段の登録・モデル
# ---------------------------------------------------------------------------


class TestStageRegistration:
    def test_stage_runs_right_after_source_embedding(self):
        stages = orchestrator.PIPELINE_STAGES
        assert stages.index("source_summary_ja") == stages.index("source_embedding") + 1

    def test_stage_has_label_and_known_feature(self):
        from core.llm_usage.schema import KNOWN_FEATURES
        from routes.lecture_studio import pipeline as ls_pipeline

        assert ls_pipeline.DOCUMENT_PIPELINE_STAGE_LABELS["source_summary_ja"]
        assert chunk_summary.FEATURE in KNOWN_FEATURES

    def test_feature_resolves_to_fast_tier(self, monkeypatch):
        from core.config import get_settings
        from core.llm_policy import resolve_scene_model

        assert resolve_scene_model(chunk_summary.FEATURE).model == get_settings().llm_fast_model

    def test_stage_is_not_model_policy_stage(self):
        step = next(s for s in orchestrator._PIPELINE_STEPS if s.name == "source_summary_ja")
        assert step.model_policy is False
        assert step.progress_unit == "chunks"


@pytest.mark.parametrize(
    "value,expected",
    [("ja", "ja"), (" JA ", "ja"), ("", ""), ("en", "")],
)
def test_summary_language_setting(monkeypatch, value, expected):
    import core.config as config

    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(chunk_summary_language=value))
    assert chunk_summary.summary_language() == expected


# ---------------------------------------------------------------------------
# 段 source_summary_ja
# ---------------------------------------------------------------------------


def _fake_ctx(*, resume: bool = False, artifact=None):
    calls: dict = {"saved": {}, "done": [], "started": []}
    ctx = SimpleNamespace(
        document_id="doc-1",
        chunk_index=[{"chunk_id": "c1"}, {"chunk_id": "c2"}],
        should_use_artifact=lambda stage: resume,
        artifact=lambda stage: artifact,
        report_start=lambda stage, **kw: calls["started"].append(stage),
        report_item=lambda *a, **k: None,
        report_done=lambda stage, payload=None, **kw: calls["done"].append((stage, payload)),
        save_artifact=lambda stage, value: calls["saved"].__setitem__(stage, value),
        finish_target_stage=lambda stage, payload: False,
    )
    return ctx, calls


class TestStage:
    def test_disabled_setting_skips_without_llm(self, monkeypatch):
        monkeypatch.setattr(orchestrator, "chunk_summary_language", lambda: "")

        def _boom(*a, **k):
            raise AssertionError("must not summarize when disabled")

        monkeypatch.setattr(orchestrator, "summarize_document_chunks", _boom)
        ctx, calls = _fake_ctx()
        assert orchestrator._stage_source_summary_ja(ctx) is False
        assert calls["done"][0][1]["skipped"] == "disabled"
        assert calls["started"] == []

    def test_enabled_summarizes_document(self, monkeypatch):
        monkeypatch.setattr(orchestrator, "chunk_summary_language", lambda: "ja")
        seen = {}

        def _fake(document_id, **kw):
            seen["doc"] = document_id
            return chunk_summary.SummaryStats(document_ids=[document_id], targets=2, summarized=2)

        monkeypatch.setattr(orchestrator, "summarize_document_chunks", _fake)
        ctx, calls = _fake_ctx()
        orchestrator._stage_source_summary_ja(ctx)
        assert seen["doc"] == "doc-1"
        payload = calls["done"][0][1]
        assert payload["summarized"] == 2 and payload["language"] == "ja"
        assert calls["saved"]["source_summary_ja"]["summarized"] == 2

    def test_failure_is_not_fatal(self, monkeypatch):
        monkeypatch.setattr(orchestrator, "chunk_summary_language", lambda: "ja")

        def _fail(*a, **k):
            raise RuntimeError("db down")

        monkeypatch.setattr(orchestrator, "summarize_document_chunks", _fail)
        ctx, calls = _fake_ctx()
        assert orchestrator._stage_source_summary_ja(ctx) is False
        assert calls["done"][0][1]["failed_stage"] is True

    def test_resume_uses_artifact(self, monkeypatch):
        def _boom(*a, **k):
            raise AssertionError("must not summarize on resume")

        monkeypatch.setattr(orchestrator, "summarize_document_chunks", _boom)
        ctx, calls = _fake_ctx(resume=True, artifact={"summarized": 5})
        orchestrator._stage_source_summary_ja(ctx)
        assert calls["done"][0][1] == {"summarized": 5}
        assert calls["saved"] == {}


# ---------------------------------------------------------------------------
# 要約づくり
# ---------------------------------------------------------------------------


class _Result:
    def __init__(self, rows=(), rowcount=1):
        self._rows = list(rows)
        self.rowcount = rowcount

    def mappings(self):
        return self

    def all(self):
        return list(self._rows)

    def fetchall(self):
        return list(self._rows)


class _SummarySession:
    def __init__(self, target_rows=(), document_rows=()):
        self.target_rows = list(target_rows)
        self.document_rows = list(document_rows)
        self.sql: list[str] = []
        self.updates: list[dict] = []
        self.commits = 0
        self.closed = False

    def execute(self, sql, params=None):
        text = str(sql)
        self.sql.append(text)
        if text.lstrip().startswith("UPDATE chunks"):
            self.updates.append(dict(params or {}))
            return _Result(rowcount=1)
        if "SELECT DISTINCT c.document_id" in text:
            return _Result(self.document_rows)
        return _Result(self.target_rows)

    def commit(self):
        self.commits += 1

    def close(self):
        self.closed = True


def _targets():
    return [
        {"id": "c1", "text": "Phase 3 trains until the loss is below 3e-3.", "section_title": "Four-phase training", "document_title": "Paper"},
        {"id": "c2", "text": "Another paragraph.", "section_title": "", "document_title": "Paper"},
        {"id": "c3", "text": "   ", "section_title": "", "document_title": "Paper"},
    ]


class TestSummarizeDocumentChunks:
    @pytest.fixture(autouse=True)
    def _model(self, monkeypatch):
        monkeypatch.setattr(chunk_summary, "_resolve_model", lambda: ("fast-model", "low"))

    def test_only_missing_selects_null_summary_rows(self):
        session = _SummarySession(_targets())
        chunk_summary.select_summary_targets(session, "doc-1", only_missing=True)
        assert "c.summary_ja IS NULL" in session.sql[-1]
        assert "c.embedding IS NOT NULL" in session.sql[-1]
        chunk_summary.select_summary_targets(session, "doc-1", only_missing=False)
        assert "summary_ja IS NULL" not in session.sql[-1]

    def test_generates_embeds_and_persists_with_text_guard(self):
        session = _SummarySession(_targets())
        generated: list = []

        def _gen(messages, *, model=None, reasoning_effort=None):
            generated.append((model, reasoning_effort, messages[1]["content"]))
            return "要約: 四段階学習（Four-phase training）の第 3 段階（Phase 3）では損失が 3×10⁻³ を下回るまで調整する。"

        embedded: list = []

        def _embed(texts):
            embedded.append(list(texts))
            return [[0.1, 0.2] for _ in texts]

        stats = chunk_summary.summarize_document_chunks(
            "doc-1", session_factory=lambda: session, generate=_gen, embed=_embed, max_workers=1,
        )
        assert stats.targets == 3
        assert stats.summarized == 2
        assert stats.skipped_empty == 1
        assert stats.failed == 0
        assert all(m == "fast-model" and e == "low" for m, e, _ in generated)
        assert "節: Four-phase training" in generated[0][2]
        # 「要約:」の前置きは外す
        assert embedded[0][0].startswith("四段階学習（Four-phase training）")
        assert [u["id"] for u in session.updates] == ["c1", "c2"]
        assert session.updates[0]["text"] == _targets()[0]["text"]
        update_sql = next(s for s in session.sql if s.lstrip().startswith("UPDATE chunks"))
        assert "AND text = :text" in update_sql
        assert "embedding_ja = CAST(:embedding AS vector)" in update_sql
        assert session.closed

    def test_generation_failure_is_counted_not_raised(self):
        session = _SummarySession(_targets()[:2])

        def _gen(messages, **kw):
            raise RuntimeError("refused")

        stats = chunk_summary.summarize_document_chunks(
            "doc-1", session_factory=lambda: session, generate=_gen,
            embed=lambda texts: [[0.0] for _ in texts], max_workers=1,
        )
        assert stats.failed == 2 and stats.summarized == 0
        assert session.updates == []

    def test_embedding_failure_is_counted_not_raised(self):
        session = _SummarySession(_targets()[:1])

        def _embed(texts):
            raise RuntimeError("embed down")

        stats = chunk_summary.summarize_document_chunks(
            "doc-1", session_factory=lambda: session,
            generate=lambda m, **kw: "要約", embed=_embed, max_workers=1,
        )
        assert stats.failed == 1 and stats.summarized == 0

    def test_dry_run_does_not_call_llm(self):
        session = _SummarySession(_targets())

        def _boom(*a, **k):
            raise AssertionError("dry run must not call LLM")

        stats = chunk_summary.summarize_document_chunks(
            "doc-1", session_factory=lambda: session, generate=_boom, embed=_boom, dry_run=True,
        )
        assert stats.targets == 3 and stats.summarized == 0

    def test_parallel_workers_keep_order(self):
        session = _SummarySession(_targets()[:2])
        stats = chunk_summary.summarize_document_chunks(
            "doc-1", session_factory=lambda: session,
            generate=lambda m, **kw: "要約 " + m[1]["content"][-30:],
            embed=lambda texts: [[0.0] for _ in texts], max_workers=4,
        )
        assert stats.summarized == 2
        assert [u["id"] for u in session.updates] == ["c1", "c2"]


def test_clean_summary_strips_fences_labels_and_caps_length():
    assert chunk_summary.clean_summary("```\n要約：本文\n```") == "本文"
    assert chunk_summary.clean_summary(None) == ""
    assert len(chunk_summary.clean_summary("あ" * 2000)) == 600


def test_prompt_keeps_english_terms_in_parentheses():
    messages = chunk_summary.build_summary_messages("x" * 10000, section_title="S", document_title="T")
    assert "括弧で残す" in messages[0]["content"]
    assert "150〜300 字" in messages[0]["content"]
    assert len(messages[1]["content"]) < 6200


# ---------------------------------------------------------------------------
# 埋め戻し CLI
# ---------------------------------------------------------------------------


class TestBackfill:
    def _mod(self):
        from scripts import backfill_chunk_summaries_ja as mod

        return mod

    def test_all_selects_documents_with_null_summaries(self, monkeypatch):
        mod = self._mod()
        monkeypatch.setattr(mod, "summary_language", lambda: "ja")
        session = _SummarySession(document_rows=[("doc-a",), ("doc-b",)])
        seen: list = []

        def _summ(doc, **kw):
            seen.append((doc, kw["only_missing"], kw["dry_run"]))
            return chunk_summary.SummaryStats(document_ids=[doc], targets=3, summarized=3)

        args = mod.argparse.Namespace(document_id=[], all=True, dry_run=False)
        totals = mod.run(args, session_factory=lambda: session, summarize=_summ)
        assert "WHERE c.summary_ja IS NULL" in session.sql[0]
        assert seen == [("doc-a", True, False), ("doc-b", True, False)]
        assert totals["summarized"] == 6 and totals["documents"] == 2

    def test_document_ids_are_deduplicated_and_dry_run_passed(self, monkeypatch):
        mod = self._mod()
        monkeypatch.setattr(mod, "summary_language", lambda: "ja")
        seen: list = []

        def _summ(doc, **kw):
            seen.append((doc, kw["dry_run"]))
            return chunk_summary.SummaryStats(document_ids=[doc], targets=1)

        args = mod.argparse.Namespace(document_id=["d1", "d1", "d2"], all=False, dry_run=True)
        mod.run(args, session_factory=lambda: _SummarySession(), summarize=_summ)
        assert seen == [("d1", True), ("d2", True)]

    def test_disabled_language_does_nothing(self, monkeypatch):
        mod = self._mod()
        monkeypatch.setattr(mod, "summary_language", lambda: "")

        def _boom(*a, **k):
            raise AssertionError("must not run when disabled")

        args = mod.argparse.Namespace(document_id=[], all=True, dry_run=False)
        assert mod.run(args, session_factory=_boom, summarize=_boom)["documents"] == 0

    def test_requires_target(self):
        mod = self._mod()
        with pytest.raises(SystemExit):
            mod.main([])


class TestNoContentMarker:
    @pytest.fixture(autouse=True)
    def _model(self, monkeypatch):
        monkeypatch.setattr(chunk_summary, "_resolve_model", lambda: ("fast-model", "low"))

    @pytest.mark.parametrize("raw", ["NONE", " none ", "「NONE」", "```\nNONE\n```", "NONE。"])
    def test_marker_variants(self, raw):
        assert chunk_summary.is_no_content(raw)
        assert chunk_summary.clean_summary(raw) == chunk_summary.NO_CONTENT_MARKER

    def test_summary_mentioning_none_is_not_marker(self):
        assert not chunk_summary.is_no_content("NONE ではない普通の要約")

    def test_prompt_asks_for_marker(self):
        messages = chunk_summary.build_summary_messages("x")
        assert "NONE とだけ出力する" in messages[0]["content"]

    def test_marker_rows_stay_null_and_are_counted(self):
        session = _SummarySession(_targets()[:2])
        answers = {"Phase 3": "要約その1", "Another": "NONE"}

        def _gen(messages, **kw):
            body = messages[1]["content"]
            return next(v for k, v in answers.items() if k in body)

        embedded: list = []

        def _embed(texts):
            embedded.extend(texts)
            return [[0.0] for _ in texts]

        stats = chunk_summary.summarize_document_chunks(
            "doc-1", session_factory=lambda: session, generate=_gen, embed=_embed, max_workers=1,
        )
        assert stats.no_content == 1 and stats.summarized == 1 and stats.failed == 0
        assert embedded == ["要約その1"]
        assert [u["id"] for u in session.updates] == ["c1"]
        assert stats.as_dict()["no_content"] == 1
