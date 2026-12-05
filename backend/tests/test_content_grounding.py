"""質問ボタン統合 + 出典3分類（教材/別の資料/モデル生成）のテスト。

- 「教材に沿って質問」「自由に質問・探索」ボタンが単一の送信ボタン（#send-btn、
  学習UI再編で「質問」→「送信」に改称）に統合されていること
- search_chunks_with_metadata が material_id を返すこと（教材スコープ判定に必要）
- learning_chat が origin（course_material/other_material）と content_grounding を
  正しい優先順位（教材 > 別の資料 > モデル生成）で計算・返却すること
- フロントの回答バブル・出典タブに出所バッジが表示されること
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "api"))

LEARNING = ROOT / "backend" / "api" / "routes" / "learning.py"
SERVICES = ROOT / "backend" / "api" / "services.py"
SCHEMAS = ROOT / "backend" / "api" / "schemas.py"
INDEX_HTML = ROOT / "frontend" / "public" / "index.html"
APP_JS = ROOT / "frontend" / "public" / "js" / "app.js"
STYLES = ROOT / "frontend" / "public" / "css" / "styles.css"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class TestButtonConsolidation:
    def test_only_one_ask_button_in_markup(self):
        html = _read(INDEX_HTML)
        assert 'id="send-explore"' not in html
        assert 'id="send-btn"' in html
        # 学習UI再編（docs/features/learning_ui_inspect_hover_design.md §3.3）で
        # 「質問」→「送信」に改称（視覚階層: プライマリ=送信のみ）。
        assert ">送信<" in html
        assert "教材に沿って質問" not in html
        assert "自由に質問・探索" not in html

    def test_no_dangling_explore_button_references_in_js(self):
        js = _read(APP_JS)
        assert "send-explore" not in js

    def test_single_button_sends_adaptively_like_enter_key(self):
        js = _read(APP_JS)
        body = js.split("function initInput()")[1].split("\n  function ")[0]
        assert "function sendCurrent()" in body
        assert 'sendWith(Session.inDetour() ? "explore" : "on_path")' in body
        assert "btn.addEventListener(\"click\", sendCurrent)" in body

    def test_voice_button_hidden_during_lecture_mode(self):
        """レクチャーモード中はハンズフリー音声ボタンも隠す（マイク競合を避ける）。"""
        js = _read(APP_JS)
        assert 'document.getElementById("voice-mode-btn")' in js
        assert "if (voiceState.active) stopVoiceMode();" in js


class TestSearchChunksMaterialId:
    def test_query_selects_material_id(self):
        source = _read(SERVICES)
        body = source.split("def search_chunks_with_metadata")[1].split("\ndef ")[0]
        # IK-1191: SQL 本体は search_chunks_sql に切り出した。
        sql_body = source.split("def search_chunks_sql")[1].split("\ndef ")[0]
        assert "c.material_id" in sql_body
        assert '"material_id"' in body


class TestSchemaFields(object):
    def test_source_tier_item_has_origin(self):
        source = _read(SCHEMAS)
        body = source.split("class SourceTierItem")[1].split("\nclass ")[0]
        assert "origin: str" in body

    def test_chat_response_has_content_grounding(self):
        source = _read(SCHEMAS)
        body = source.split("class LearningChatResponse")[1].split("\nclass ")[0]
        assert "content_grounding: str | None = None" in body


class TestGroundingClassificationWiring:
    def test_course_material_ids_computed_from_course_sources(self):
        """course_material_ids はコースの sources[].material_id 集合（dict/truthy フィルタ込み）。

        Tier3-18: 素の dict 内包表記から `core.course_data.course_source_material_ids`
        （同じフィルタ条件を持つ共有アクセサ）経由に置換された。フィルタ条件自体は
        `core/course_data.py::course_source_material_ids`/`course_sources` 側で検証する
        （tests/core/test_course_data.py）。
        """
        source = _read(LEARNING)
        assert "course_material_ids = set(course_source_material_ids(course_data))" in source
        assert "from core.course_data import (" in source
        assert "course_source_material_ids," in source

    def test_origin_assigned_per_cited_source(self):
        source = _read(LEARNING)
        # IK-0432: 出典1件の組み立ては _adopted_source_entry に一本化（本体 RAG と前提知識の説明）。
        assert '"course_material" if result.get("material_id") in course_material_ids else "other_material"' in source
        assert "_source = _adopted_source_entry(_citation_numbers, r, course_material_ids)" in source

    def test_grounding_precedence_course_over_other_over_model(self):
        source = _read(LEARNING)
        block = source.split("# 回答内容の出所分類")[1].split("\n\n")[0]
        # IK-0382: トピック教材は「注入した」だけでは根拠に数えず、問いに関わるときだけ数える。
        assert 'if topic_material_grounds or any(s["origin"] == "course_material" for s in cited_sources):' in block
        assert 'content_grounding = "course_material"' in block
        assert 'elif cited_sources:' in block
        assert 'content_grounding = "other_material"' in block
        assert 'content_grounding = "model_generated"' in block

    def test_topic_material_counts_as_course_material(self):
        source = _read(LEARNING)
        assert "has_topic_material = False" in source
        assert "has_topic_material = True" in source
        # IK-0382: 注入したトピック教材が根拠になるのは問いに関わるときだけ（決定論の判定）。
        # IK-0396: 前提確認の往復では元の質問（_turn_question）で判定する。
        assert "topic_material_grounds = _topic_material_engages_message(body, topic_material, message=_turn_question)" in source

    def test_topic_material_floors_overall_tier_to_source(self):
        """トピック教材を注入した回答を out_of_source にしない（grounding との矛盾表示防止）。

        「📘 教材から回答」(content_grounding=course_material) と「参考」(out_of_source)
        バナーが同時に出る矛盾の再発防止。approved への昇格はしない（tier_floor の下限は source）。
        """
        source = _read(LEARNING)
        blocks = source.split("overall_tier = aggregate_overall_tier")[1:]
        assert blocks, "aggregate_overall_tier の呼び出しが見つからない（実装が変わった？）"
        # 是正 F4（2026-09-10）以降、集約は2箇所ある（本体 RAG と前提知識の3段解決）。
        # どちらも「トピック教材を注入したら tier を source まで引き上げる」を持つこと。
        for block in blocks:
            window = block[:600]
            assert (
                "if topic_material_grounds:" in window
                or "if has_course_topic_material:" in window
            )
            assert "overall_tier = tier_floor(overall_tier, TIER_SOURCE)" in window

    def test_response_includes_content_grounding(self):
        source = _read(LEARNING)
        tail = source.split("return LearningChatResponse(")[-1][:400]
        assert "content_grounding=content_grounding," in tail


class TestFrontendGroundingDisplay:
    def test_grounding_meta_and_badge_helpers_exist(self):
        js = _read(APP_JS)
        assert "GROUNDING_META" in js
        assert "course_material:" in js
        assert "other_material:" in js
        assert "model_generated:" in js
        assert "function groundingBadge(g)" in js

    def test_chat_bubble_shows_grounding_badge(self):
        js = _read(APP_JS)
        body = js.split("function renderAiContent(text, msg)")[1].split("\n  function ")[0]
        assert "msg.content_grounding" in body
        assert "groundingBadge(msg.content_grounding)" in body

    def test_message_state_persists_content_grounding(self):
        js = _read(APP_JS)
        assert "state.lastGrounding = data.content_grounding || null;" in js
        assert "content_grounding: data.content_grounding || null," in js

    def test_sources_tab_shows_grounding_banner_and_origin_badge(self):
        js = _read(APP_JS)
        body = js.split("function renderSourcesTab()")[1].split("\n  function ")[0]
        assert "groundingMeta(state.lastGrounding)" in body
        assert "lx-grounding-banner" in body
        assert "ORIGIN_LABEL[s.origin]" in body

    def test_styles_exist(self):
        css = _read(STYLES)
        assert ".grounding-badge" in css
        assert ".lx-grounding-banner" in css
        assert ".lx-origin-badge" in css
