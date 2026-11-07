"""IK-1177: 教員の Copilot が層をまたぐ問い（承認と台帳・外部結果の置き場・学生からの見え方）に答える。

- 文脈ログ: 往復ごとに分類と引いた節・素通しした節を 1 行で残す（原因確定用）。
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
for _p in (str(BACKEND), str(BACKEND / "api")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tests.test_admin_assistant import _headers, api, pytestmark_api  # noqa: E402,F401


def _chat_context_records(caplog) -> list[dict]:
    out = []
    for rec in caplog.records:
        msg = rec.getMessage()
        if msg.startswith("assistant_chat_context "):
            out.append(json.loads(msg[len("assistant_chat_context "):]))
    return out


@pytestmark_api
class TestChatContextLog:
    def test_guidance_logs_hits_and_pasted_section(self, api, caplog):
        client, _store, _mp, _svc = api
        caplog.set_level(logging.INFO, logger="routes.admin_assistant")
        r = client.post("/api/admin/assistant/chat",
                        json={"message": "教材のアップロード方法を教えて",
                              "screen_context": {"tab": "materials"}},
                        headers=_headers("TEACHER"))
        assert r.status_code == 200
        recs = _chat_context_records(caplog)
        assert len(recs) == 1
        rec = recs[0]
        assert rec["intent"] == "guidance"
        assert rec["source"] == "heuristic"
        assert rec["tab"] == "materials"
        assert rec["pasted"].startswith("admin_operations/")
        assert rec["kb_hits"] and all("score" in h and "doc" in h for h in rec["kb_hits"])
        assert isinstance(rec["manual_hits"], list)
        # 発話の逐語は残さない
        assert "アップロード方法を教えて" not in json.dumps(rec, ensure_ascii=False)

    def test_log_keeps_only_selection_keys(self, api, caplog):
        client, _store, _mp, _svc = api
        caplog.set_level(logging.INFO, logger="routes.admin_assistant")
        client.post("/api/admin/assistant/chat",
                    json={"message": "教材のアップロード方法を教えて",
                          "screen_context": {"tab": "materials",
                                             "selection": {"material_id": "m-secret-1"}}},
                    headers=_headers("TEACHER"))
        rec = _chat_context_records(caplog)[0]
        assert rec["selection_keys"] == ["material_id"]
        assert "m-secret-1" not in json.dumps(rec)
