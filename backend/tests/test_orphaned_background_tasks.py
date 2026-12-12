"""起動時に、前のプロセスが残した実行中タスクを失敗に倒す（IK-1397）。

バックグラウンドのタスクはプロセス内のスレッドで走るので、サーバの再起動で
``pending`` / ``processing`` の行だけが残り、同じ教材の再実行が 409 のままになっていた。
``services.fail_orphaned_background_tasks`` を lifespan で 1 回呼ぶ。

DB 不要のフェイクセッション（``services._pg_session`` の差し替え）で、出す SQL と
例外時の振る舞いを確かめる。
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))

_MAIN_PY = os.path.join(os.path.dirname(__file__), "..", "api", "main.py")


class _Result:
    def __init__(self, rowcount):
        self.rowcount = rowcount


class _FakeSession:
    def __init__(self, rowcount=3, raise_on_execute=False):
        self.rowcount = rowcount
        self.raise_on_execute = raise_on_execute
        self.statements: list[str] = []
        self.params: list[dict] = []
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def execute(self, stmt, params=None):
        self.statements.append(str(stmt))
        self.params.append(dict(params or {}))
        if self.raise_on_execute:
            raise RuntimeError("db down")
        return _Result(self.rowcount)

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True


def _normalized(sql: str) -> str:
    return " ".join(sql.split())


class TestFailOrphanedBackgroundTasks:
    def test_marks_pending_and_processing_as_failed_with_reason(self, monkeypatch):
        from api import services

        fake = _FakeSession(rowcount=14)
        monkeypatch.setattr(services, "_pg_session", lambda: fake)

        assert services.fail_orphaned_background_tasks() == 14
        # タスク・解析の run・教材の 3 つを同じ理由で失敗に倒す（run と教材は 12-11 追加）。
        assert len(fake.statements) == 3
        runs_sql = _normalized(fake.statements[1])
        assert "UPDATE document_analysis_runs" in runs_sql and "status = 'running'" in runs_sql
        docs_sql = _normalized(fake.statements[2])
        assert "UPDATE documents" in docs_sql and "status = 'processing'" in docs_sql
        sql = _normalized(fake.statements[0])
        assert sql.startswith("UPDATE background_tasks")
        assert "status = 'failed'" in sql
        assert "error_message = :msg" in sql
        assert "status IN ('pending', 'processing')" in sql
        # completed / failed の行には触れない（条件は実行中の 2 状態だけ）
        assert "'completed'" not in sql
        assert fake.params[0]["msg"] == services.ORPHANED_TASK_MESSAGE
        assert services.ORPHANED_TASK_MESSAGE.strip()
        assert fake.committed and fake.closed and not fake.rolled_back

    def test_does_not_delete_rows(self, monkeypatch):
        from api import services

        fake = _FakeSession()
        monkeypatch.setattr(services, "_pg_session", lambda: fake)
        services.fail_orphaned_background_tasks()
        assert not any("DELETE" in s.upper() for s in fake.statements)

    def test_returns_zero_and_rolls_back_on_error(self, monkeypatch):
        from api import services

        fake = _FakeSession(raise_on_execute=True)
        monkeypatch.setattr(services, "_pg_session", lambda: fake)

        assert services.fail_orphaned_background_tasks() == 0
        assert fake.rolled_back and fake.closed and not fake.committed

    def test_zero_rows_returns_zero(self, monkeypatch):
        from api import services

        fake = _FakeSession(rowcount=0)
        monkeypatch.setattr(services, "_pg_session", lambda: fake)
        assert services.fail_orphaned_background_tasks() == 0


class TestLifespanCallsCleanup:
    def _lifespan_source(self) -> str:
        with open(_MAIN_PY, encoding="utf-8") as fh:
            source = fh.read()
        start = source.index("async def _lifespan(")
        end = source.index("\nasync def ", start + 1) if "\nasync def " in source[start + 1:] else len(source)
        return source[start:end]

    def test_lifespan_calls_fail_orphaned_background_tasks_once(self):
        body = self._lifespan_source()
        assert len(re.findall(r"fail_orphaned_background_tasks\(\)", body)) == 1

    def test_cleanup_runs_after_migrations(self):
        body = self._lifespan_source()
        call = body.index("fail_orphaned_background_tasks()")
        migrations = body.find("run_migrations")
        assert migrations != -1 and migrations < call

    def test_cleanup_failure_does_not_stop_startup(self):
        body = self._lifespan_source()
        call = body.index("fail_orphaned_background_tasks()")
        # 呼び出しは try の中にあり、except で warning に落とす（起動を止めない）
        before = body[:call]
        after = body[call:]
        assert before.rfind("try:") > before.rfind("except")
        assert "except Exception" in after[:600]
