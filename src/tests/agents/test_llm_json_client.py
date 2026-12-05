"""Tests for provider-aware agent LLM client."""
from __future__ import annotations

import contextvars
import sys
import threading
from types import ModuleType

import pytest

from episteme_graph.agents.llm_json_client import (
    ProviderJSONLLMClient,
    _call_with_wall_timeout,
    recover_truncated_json,
)


def test_generate_uses_core_llm_provider_router(monkeypatch):
    calls = []
    wall_timeouts = []
    core_mod = ModuleType("core")
    llm_mod = ModuleType("core.llm")

    def fake_generate_text(**kwargs):
        calls.append(kwargs)
        return '{"ok": true}'

    def fake_wall_timeout(func, timeout_seconds, *args, **kwargs):
        wall_timeouts.append(timeout_seconds)
        return func(*args, **kwargs)

    llm_mod.generate_text = fake_generate_text
    monkeypatch.setitem(sys.modules, "core", core_mod)
    monkeypatch.setitem(sys.modules, "core.llm", llm_mod)
    monkeypatch.delenv("AGENT_LLM_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("AGENT_LLM_WALL_TIMEOUT_SECONDS", raising=False)
    monkeypatch.setattr(
        "episteme_graph.agents.llm_json_client._call_with_wall_timeout",
        fake_wall_timeout,
    )
    client = ProviderJSONLLMClient(model="gemini-2.5-pro")

    result = client.generate([{"role": "user", "content": "return json"}])

    assert result == {"ok": True}
    assert calls[0]["model"] == "gemini-2.5-pro"
    assert calls[0]["temperature"] == 0.0
    assert calls[0]["timeout"] == 300.0
    assert wall_timeouts == [330.0]


def test_generate_allows_explicit_wall_timeout(monkeypatch):
    wall_timeouts = []
    core_mod = ModuleType("core")
    llm_mod = ModuleType("core.llm")

    def fake_generate_text(**kwargs):
        return '{"ok": true}'

    def fake_wall_timeout(func, timeout_seconds, *args, **kwargs):
        wall_timeouts.append(timeout_seconds)
        return func(*args, **kwargs)

    llm_mod.generate_text = fake_generate_text
    monkeypatch.setitem(sys.modules, "core", core_mod)
    monkeypatch.setitem(sys.modules, "core.llm", llm_mod)
    monkeypatch.setenv("AGENT_LLM_TIMEOUT_SECONDS", "12")
    monkeypatch.setenv("AGENT_LLM_WALL_TIMEOUT_SECONDS", "20")
    monkeypatch.setattr(
        "episteme_graph.agents.llm_json_client._call_with_wall_timeout",
        fake_wall_timeout,
    )

    result = ProviderJSONLLMClient().generate([{"role": "user", "content": "return json"}])

    assert result == {"ok": True}
    assert wall_timeouts == [20.0]


def test_default_model_is_delegated_to_core_settings(monkeypatch):
    monkeypatch.delenv("LLM_ANALYSIS_MODEL", raising=False)
    client = ProviderJSONLLMClient()
    assert client.model is None


@pytest.mark.parametrize(
    "assembly,request_override,wall_override,expected_request,expected_wall",
    [
        (False, None, None, 300.0, 330.0),
        (True, None, None, 600.0, 660.0),
        (True, "12", None, 12.0, 42.0),
        (True, None, "20", 600.0, 20.0),
        (True, "12", "20", 12.0, 20.0),
    ],
)
def test_stage_timeout_defaults_and_deployment_precedence(
    monkeypatch, assembly, request_override, wall_override, expected_request, expected_wall,
):
    from episteme_graph.agents.component_assembly.llm_client import ComponentAssemblyLLMClient

    for key, value in (
        ("AGENT_LLM_TIMEOUT_SECONDS", request_override),
        ("AGENT_LLM_WALL_TIMEOUT_SECONDS", wall_override),
    ):
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    calls = []
    llm_mod = ModuleType("core.llm")
    llm_mod.generate_text = lambda **kwargs: calls.append(kwargs) or '{"ok": true}'
    monkeypatch.setitem(sys.modules, "core", ModuleType("core"))
    monkeypatch.setitem(sys.modules, "core.llm", llm_mod)
    walls = []

    def invoke(func, wall, **kwargs):
        walls.append(wall)
        return func(**kwargs)

    monkeypatch.setattr("episteme_graph.agents.llm_json_client._call_with_wall_timeout", invoke)
    client = ComponentAssemblyLLMClient() if assembly else ProviderJSONLLMClient()
    assert client.generate([]) == {"ok": True}
    assert len(calls) == 1  # No retry or additional call is introduced.
    assert calls[0]["timeout"] == expected_request
    assert walls == [expected_wall]


@pytest.mark.parametrize("value", [0.0, -1.0, float("inf"), float("nan")])
@pytest.mark.parametrize("argument", ["timeout_seconds", "wall_timeout_seconds"])
def test_constructor_timeout_must_be_finite_and_positive(argument, value):
    with pytest.raises(ValueError, match="finite and positive"):
        ProviderJSONLLMClient(**{argument: value})


def test_explicit_client_timeouts_and_timeout_error_do_not_retry(monkeypatch):
    monkeypatch.delenv("AGENT_LLM_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("AGENT_LLM_WALL_TIMEOUT_SECONDS", raising=False)
    llm_mod = ModuleType("core.llm")
    llm_mod.generate_text = lambda **kwargs: "{}"
    monkeypatch.setitem(sys.modules, "core", ModuleType("core"))
    monkeypatch.setitem(sys.modules, "core.llm", llm_mod)
    calls = []

    def expire(func, wall, **kwargs):
        calls.append((wall, kwargs["timeout"]))
        raise TimeoutError("worker may still be running")

    monkeypatch.setattr("episteme_graph.agents.llm_json_client._call_with_wall_timeout", expire)
    client = ProviderJSONLLMClient(timeout_seconds=80, wall_timeout_seconds=100)
    with pytest.raises(TimeoutError):
        client.generate([])
    assert calls == [(100, 80)]
    assert client.calls == 1


# --- truncated-JSON recovery (max_tokens cutoff) ----------------------------


def test_recover_truncated_json_recovers_complete_array_elements():
    # Output cut off inside the 3rd object, after a key with no value — exactly
    # the shape produced when the model hits its max-token ceiling.
    truncated = (
        '{"document_id": "doc1", "components": ['
        '{"component_id": "comp_001", "label": "A"}, '
        '{"component_id": "comp_002", "label": "B"}, '
        '{"component_id": "comp_003", "label": "C", "evidence_ids":'
    )
    recovered = recover_truncated_json(truncated)
    assert recovered is not None
    ids = [c["component_id"] for c in recovered["components"]]
    assert ids == ["comp_001", "comp_002", "comp_003"]
    assert recovered["document_id"] == "doc1"
    # comp_003 keeps its complete fields and drops only the dangling key.
    assert recovered["components"][-1]["label"] == "C"
    assert "evidence_ids" not in recovered["components"][-1]


def test_recover_truncated_json_cut_inside_string():
    truncated = '{"components": [{"component_id": "comp_001"}], "summary": "half a sen'
    recovered = recover_truncated_json(truncated)
    assert recovered is not None
    assert [c["component_id"] for c in recovered["components"]] == ["comp_001"]
    assert "summary" not in recovered


def test_recover_truncated_json_cut_inside_number():
    truncated = '{"a": 1, "b": 234'
    recovered = recover_truncated_json(truncated)
    assert recovered == {"a": 1}


def test_recover_truncated_json_returns_none_for_unsalvageable():
    assert recover_truncated_json("not json at all") is None
    assert recover_truncated_json("{") is None


def test_parse_json_uses_recovery_on_truncation():
    client = ProviderJSONLLMClient()
    truncated = (
        '{"components": ['
        '{"component_id": "comp_001"}, '
        '{"component_id": "comp_002", "label":'
    )
    parsed = client._parse_json(truncated)
    assert [c["component_id"] for c in parsed["components"]] == [
        "comp_001",
        "comp_002",
    ]
    assert client.last_parse_error is not None
    assert "recovered_truncated_json" in client.last_parse_error


def test_parse_json_clean_output_sets_no_parse_error():
    client = ProviderJSONLLMClient()
    parsed = client._parse_json('{"components": [{"component_id": "comp_001"}]}')
    assert parsed["components"][0]["component_id"] == "comp_001"
    assert client.last_parse_error is None


# --- per-tier max_tokens resolution -----------------------------------------


def test_resolve_max_tokens_uses_core_resolver(monkeypatch):
    core_mod = ModuleType("core")
    llm_mod = ModuleType("core.llm")
    captured = []

    def fake_max_tokens_for_model(model):
        captured.append(model)
        return 777_000

    llm_mod.max_tokens_for_model = fake_max_tokens_for_model
    monkeypatch.setitem(sys.modules, "core", core_mod)
    monkeypatch.setitem(sys.modules, "core.llm", llm_mod)
    monkeypatch.delenv("AGENT_LLM_MAX_TOKENS", raising=False)

    client = ProviderJSONLLMClient(model="deep-m")
    assert client._resolve_max_tokens() == 777_000
    assert captured == ["deep-m"]


def test_resolve_max_tokens_env_override_takes_precedence(monkeypatch):
    monkeypatch.setenv("AGENT_LLM_MAX_TOKENS", "5000")
    client = ProviderJSONLLMClient(model="deep-m")
    assert client._resolve_max_tokens() == 5000


# --- wall-timeout thread must inherit the caller's contextvars ---------------
#
# 背景: backend 側の ``core.llm`` 入口は model 未指定のとき
# ``core.llm_policy.model_override`` / ``core.llm_usage.context`` の contextvar を
# 読んでモデルと帰属を決める（M層 §3 / U層 §6）。素の ``threading.Thread`` は
# 空のコンテキストで始まるため、ここでコピーしないと M層のモデル選択が
# パイプライン主要ステージ全部で無効化され、U層の帰属も unattributed になる。


def test_wall_timeout_thread_inherits_contextvars():
    probe: contextvars.ContextVar[str] = contextvars.ContextVar(
        "agent_wall_timeout_probe", default="unset"
    )
    seen: dict = {}

    def inner():
        seen["value"] = probe.get()
        seen["thread"] = threading.current_thread().name
        return "done"

    token = probe.set("carried-into-thread")
    try:
        caller_thread = threading.current_thread().name
        assert _call_with_wall_timeout(inner, 10.0) == "done"
    finally:
        probe.reset(token)

    assert seen["value"] == "carried-into-thread"
    # 本当に別スレッドで走っている（= copy_context に意味がある）。
    assert seen["thread"] != caller_thread


def test_wall_timeout_thread_does_not_leak_context_writes_back():
    probe: contextvars.ContextVar[str] = contextvars.ContextVar(
        "agent_wall_timeout_probe_leak", default="unset"
    )

    def inner():
        probe.set("written-in-thread")
        return probe.get()

    token = probe.set("caller-value")
    try:
        assert _call_with_wall_timeout(inner, 10.0) == "written-in-thread"
        # コピーなので呼び出し元のコンテキストは汚れない。
        assert probe.get() == "caller-value"
    finally:
        probe.reset(token)


def test_wall_timeout_propagates_exceptions_and_timeouts():
    def boom():
        raise ValueError("inner failure")

    with pytest.raises(ValueError, match="inner failure"):
        _call_with_wall_timeout(boom, 10.0)

    def slow():
        threading.Event().wait(5.0)

    with pytest.raises(TimeoutError):
        _call_with_wall_timeout(slow, 0.05)


def test_resolve_max_tokens_falls_back_when_core_unavailable(monkeypatch):
    # No core.llm.max_tokens_for_model available (isolated unit context).
    core_mod = ModuleType("core")
    llm_mod = ModuleType("core.llm")
    monkeypatch.setitem(sys.modules, "core", core_mod)
    monkeypatch.setitem(sys.modules, "core.llm", llm_mod)
    monkeypatch.delenv("AGENT_LLM_MAX_TOKENS", raising=False)

    client = ProviderJSONLLMClient()
    assert client._resolve_max_tokens() == 12000
