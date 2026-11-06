"""LLM client for ComponentAssemblyAgent."""
from __future__ import annotations

from episteme_graph.agents.llm_json_client import ProviderJSONLLMClient


class ComponentAssemblyLLMClient(ProviderJSONLLMClient):
    """Assembly gets a finite 600s request / 660s wall budget per call.

    The agent shares this client with repair and constrained refinement, so the
    same budget applies there. AGENT_LLM_* deployment overrides still win.
    A wall timeout does not cancel the provider thread; do not retry it here.
    """

    def __init__(
        self,
        model: str | None = None,
        api_key: str | None = None,
        *,
        timeout_seconds: float | None = 600.0,
        wall_timeout_seconds: float | None = 660.0,
    ) -> None:
        super().__init__(
            model=model,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            wall_timeout_seconds=wall_timeout_seconds,
        )
