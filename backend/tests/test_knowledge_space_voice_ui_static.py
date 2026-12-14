"""知識の空間の音声対話の画面（knowledge-space.js）の静的な契約（docs/features/knowledge_space_voice_design.md §8）。

- 🎤 と、確かめの「はい / いいえ」・この会話を控える のアンカーがあり、マニュアルの節に結ばれている。
- 聞き取りは window.AdminVoiceChat.createLoop へ委譲する（エンジンを書き直さない）。
- 声のルート 2 本と、対話の要求に足す response_mode / view / read_as。
- 決まった短い言葉の表は 1 か所（KV6）。
- JS は確定・承認・保存の API を呼ばない（KV1）。確かめ待ちは needs_confirm を見る（KV3）。
- 閉じる・上に画面が出る・窓を閉じる・声が無い、でマイクを切る（KV10）。会話を保存しない（KV7）。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS = (ROOT / "frontend" / "public" / "js" / "knowledge-space.js").read_text(encoding="utf-8")
CSS = (ROOT / "frontend" / "public" / "css" / "knowledge-space.css").read_text(encoding="utf-8")
ADMIN_HTML = (ROOT / "frontend" / "public" / "admin.html").read_text(encoding="utf-8")
ENGINE = (ROOT / "frontend" / "public" / "js" / "admin-voice-chat.js").read_text(encoding="utf-8")
MANUAL = ROOT / "docs" / "manual" / "teacher" / "30-admin-knowledge-space.md"

VOICE_ANCHORS = ("knowledge-space.voice", "knowledge-space.voice-confirm", "knowledge-space.talk-copy")


def _function_body(name: str) -> str:
    m = re.search(r"function " + re.escape(name) + r"\([^)]*\) \{(.*?)\n  \}\n", JS, flags=re.S)
    assert m, name
    return m.group(1)


class TestAnchorsAndManual:
    def test_anchor_carriers(self):
        for anchor in VOICE_ANCHORS:
            assert 'data-ui-anchor="' + anchor + '"' in JS or '"data-ui-anchor", "' + anchor + '"' in JS, anchor

    def test_registered_with_manual_sections(self):
        import sys

        sys.path.insert(0, str(ROOT / "backend"))
        from core.help_kb.admin_ui_anchors import ADMIN_UI_ANCHORS, KNOWN_ADMIN_UI_ANCHOR_IDS

        text = MANUAL.read_text(encoding="utf-8")
        for anchor in VOICE_ANCHORS:
            assert anchor in KNOWN_ADMIN_UI_ANCHOR_IDS
            ref = ADMIN_UI_ANCHORS[anchor]
            assert ref.startswith("teacher/30-admin-knowledge-space.md#")
            assert "{#" + ref.split("#", 1)[1] + "}" in text
        voice = text.split("{#knowledge-space-voice}", 1)[1].split("\n## ", 1)[0]
        assert "ボタンが無効になっている場合" in voice
        assert "保存しません" in voice
        assert "マイクが切れるとき" in voice
        for word in ("はい", "戻って", "一つ目", "もう一度", "音声を終わる"):
            assert word in voice


class TestEngineDelegation:
    def test_uses_admin_voice_chat_loop(self):
        assert "window.AdminVoiceChat.createLoop(" in JS
        # エンジンの区切り・無音検知を書き直さない。
        for word in ("MediaRecorder", "getUserMedia", "createAnalyser", "VOICE_SILENCE_MS"):
            assert word not in JS, word

    def test_engine_loaded_before_space(self):
        i_engine = ADMIN_HTML.index("/js/admin-voice-chat.js")
        i_space = ADMIN_HTML.index("/js/knowledge-space.js")
        assert i_engine < i_space
        assert "createLoop" in ENGINE

    def test_unsupported_disables_with_reason(self):
        body = _function_body("renderVoiceButton")
        assert "b.disabled = !ok" in body
        assert "T.voiceUnsupported" in body
        assert "isSupported" in JS


class TestRoutesAndRequest:
    def test_voice_routes(self):
        assert '"/admin/knowledge-space/voice/transcribe?language=ja"' in JS
        assert '"/admin/knowledge-space/voice/speak"' in JS
        # multipart は Content-Type を付けない経路で送り、いまの場所を手がかりに渡す。
        assert "_noJson: true" in JS
        assert 'form.append("node", st.centerRef)' in JS

    def test_talk_request_additions(self):
        body = _function_body("sendTalk")
        assert 'body.response_mode = "spoken"' in body
        assert "body.view = { focus_group: st.focusKey }" in body
        assert 'body.read_as = "guide"' in body

    def test_speaks_spoken_then_reply(self):
        body = _function_body("sendTalk")
        assert "str(d.spoken) || str(d.reply)" in body
        # 確かめの文はサーバが reply / spoken に入れて返すので、別に読み上げない。
        assert "speakText += \" \" + str(act.confirm_text)" not in body

    def test_429_stops_listening(self):
        assert body_has(_function_body("voiceTranscribe"), "r.res.status === 429", "stopVoice(")
        assert body_has(_function_body("voiceSpeak"), "r.res.status === 429", "stopVoice(")
        assert body_has(_function_body("sendTalk"), "r.res.status === 429", "stopVoice(detail)")


def body_has(body: str, *words: str) -> bool:
    return all(w in body for w in words)


class TestFixedPhrases:
    def test_single_table(self):
        assert JS.count("var FIXED_PHRASES = {") == 1
        # 読むのは照合の関数だけ（表を別の場所に写さない）。
        outside = JS.replace(_function_body("matchFixedPhrase"), "")
        code = re.sub(r"/\*.*?\*/", "", outside, flags=re.S)
        assert code.count("FIXED_PHRASES") == 1
        assert JS.count("var ORDINAL_RE = ") == 1
        m = re.search(r"var FIXED_PHRASES = \{(.*?)\};", JS, flags=re.S)
        for kind in ("yes:", "no:", "back:", "repeat:", "stop:"):
            assert kind in m.group(1)

    def test_whole_utterance_only(self):
        body = _function_body("matchFixedPhrase")
        assert "normalizePhrase(list[i]) === s" in body
        assert "indexOf" not in body  # 部分一致で発動しない

    def test_yes_no_only_with_pending(self):
        body = _function_body("handleUtterance")
        assert "st.voice.pending" in body
        assert "sendTalk(text, { spoken: true, onDone: done })" in body


class TestSafety:
    def test_no_write_or_confirm_api(self):
        paths = set(re.findall(r'"(/admin/[^"?]*)', JS))
        allowed = {
            "/admin/knowledge-space/neighborhood", "/admin/knowledge-space/search", "/admin/knowledge-space/talk",
            "/admin/knowledge-space/voice/transcribe", "/admin/knowledge-space/voice/speak",
            # 論文の図解を見る（読み取りの GET だけ・paper_visual_explainer_design.md §21.5）。
            "/admin/documents/",
        }
        assert paths <= allowed, paths - allowed
        for word in ('method: "PATCH"', 'method: "PUT"', 'method: "DELETE"', "/approve", "/confirm", "/review"):
            assert word not in JS, word

    def test_confirm_looks_at_needs_confirm(self):
        body = _function_body("sendTalk")
        assert "act.needs_confirm" in body
        assert "showConfirm(act, sentCenter, msgNode)" in body
        assert "if (act && !act.needs_confirm) runAction(act, sentCenter)" in body

    def test_action_checks_center_before_running(self):
        body = _function_body("runAction")
        assert "st.centerRef !== sentCenter" in body
        assert "T.confirmStale" in body

    def test_another_send_cancels_pending(self):
        assert "cancelPending();" in _function_body("sendTalk")

    def test_no_storage(self):
        assert "localStorage" not in JS and "sessionStorage" not in JS
        assert "navigator.clipboard" in JS


class TestMicOff:
    def test_close_stops_voice(self):
        m = re.search(r"function close\(\) \{(.*?)\n  \}", JS, flags=re.S)
        assert "stopVoice(" in m.group(1)

    def test_cards_and_window_stop_voice(self):
        assert JS.count("stopVoice(T.voiceOffCovered)") >= 2
        assert "stopVoice(T.voiceOffWindow)" in JS
        assert "stopVoice(T.voiceOffIdle)" in JS
        assert "VOICE_IDLE_OFF_MS" in JS

    def test_interrupt_paths(self):
        assert '".ks-voice-status"), "click", interruptSpeech' in JS
        assert '".ks-panel"), "click", interruptSpeech, true' in JS
        assert 'e.code === "Space"' in JS


class TestStyleAndVersion:
    def test_css(self):
        for cls in (".ks-voice-btn", ".ks-voice-status", ".ks-confirm", ".ks-mirror", ".ks-turn-kind", ".ks-talk-copy"):
            assert cls in CSS, cls

    def test_cache_bust(self):
        assert "knowledge-space.js?v=knowledge-space-20261205" in ADMIN_HTML
        assert "knowledge-space.css?v=knowledge-space-20261205" in ADMIN_HTML

    def test_check_hooks(self):
        assert "voiceSay: function (text)" in JS
        assert "voiceState: function ()" in JS
