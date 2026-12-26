"""LLM 抽象化レイヤー (Adapter) for Episteme Graph.

サービス層（extractor / chat / batch 等）は本モジュールの公開関数のみを
使用し、``import openai`` や ``import google.generativeai`` を直接行わない。

公開 API
--------
- ``generate_text(messages, ...)``   — チャット補完
- ``generate_text_with_structured_output(messages, response_format, ...)``
                                     — 構造化出力（Pydantic モデル）
- ``generate_structured_with_images(prompt, images, schema, ...)``
                                     — vision 構造化出力（OpenAI のみ、v1）
- ``generate_embeddings(texts)``     — テキスト埋め込み

内部では ``core.config.Settings`` からモデル名を取得し、
Reasoning モデル（o1, o3-mini, gpt-5 以降の世代 等）向けの自動変換を行う:

- ``system`` ロール → ``developer`` ロールへの変換
- ``temperature`` / ``max_tokens`` の自動除去
- 将来的な Gemini / Claude 対応のための拡張ポイント
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
import types
from contextlib import nullcontext
from functools import lru_cache
from typing import Any, Iterator, Literal, TypeVar

from pydantic import BaseModel

from core.config import get_settings
from core.llm_policy import effort_for_call, resolve_scene_model
from core.llm_usage.context import current_usage_context, usage_context
from core.llm_usage.observe import (
    observe_chat,
    observe_embeddings,
    observe_transcribe,
    observe_vision,
)

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


def _safe_len(value: Any) -> int:
    """``len()`` が例外を投げうる想定外入力でも安全に 0 を返す（観測フック専用）。"""
    try:
        return len(value)
    except Exception:
        return 0


def _safe_json_schema(response_format: type[BaseModel]) -> dict | None:
    """観測フック用に JSON Schema を取り出す。失敗しても本体の呼び出しを壊さない。"""
    try:
        return response_format.model_json_schema()
    except Exception:
        return None


def get_embedding_dim() -> int:
    """現在の埋め込みベクトル次元数を返す (pgvector スキーマと一致する必要がある)。"""
    return int(get_settings().llm_embedding_dim)

# ---------------------------------------------------------------------------
# マルチモード LLM パラメータ取得
# ---------------------------------------------------------------------------

LLMMode = Literal["fast", "standard", "deep"]

_OPENAI_MODE_DEFAULTS = {
    "gpt-5.4-nano",
    "gpt-5.2",
}


def get_llm_params(mode: LLMMode) -> dict[str, Any]:
    """指定モードに応じた LLM パラメータ (model, reasoning_effort) を返す。

    Parameters
    ----------
    mode : ``"fast"`` | ``"standard"`` | ``"deep"``

    Returns
    -------
    dict
        ``{"model": str, "reasoning_effort": str}``
    """
    settings = get_settings()
    mode_map: dict[str, dict[str, str]] = {
        "fast": {
            "model": settings.llm_fast_model,
            "reasoning_effort": settings.llm_fast_effort,
        },
        "standard": {
            "model": settings.llm_standard_model,
            "reasoning_effort": settings.llm_standard_effort,
        },
        "deep": {
            "model": settings.llm_deep_model,
            "reasoning_effort": settings.llm_deep_effort,
        },
    }
    params = mode_map.get(mode, mode_map["fast"]).copy()

    # LLM_PROVIDER=google/gemini の環境で LLM_STANDARD_MODEL などが未注入だと、
    # OpenAI 向けデフォルトが Vertex/Gemini に渡り 404 になる。
    # その場合はプロバイダー共通の LLM_ANALYSIS_MODEL をフォールバックとして使う。
    if settings.llm_provider != "openai" and params["model"] in _OPENAI_MODE_DEFAULTS:
        params["model"] = settings.llm_analysis_model
        params["reasoning_effort"] = None

    return params


def max_tokens_for_model(model: str | None) -> int:
    """モデル名から対応するティアの最大出力トークン数を解決する。

    エージェント LLM 呼び出しは ``model=None`` で「Settings 既定の analysis モデル」
    を指す。明示モデルが各ティアのモデル名に一致すればそのティアの上限を返し、
    一致しなければ analysis ティアの上限をフォールバックとして返す。

    Parameters
    ----------
    model : str | None
        解決対象のモデル名。None は analysis ティア（generate_text の既定）。

    Returns
    -------
    int
        当該ティアの ``max_tokens`` 値。
    """
    settings = get_settings()
    name = (model or settings.llm_analysis_model or "").strip()
    # fast / analysis / standard / deep の順に照合する。analysis を standard /
    # deep より先に見るのは、model=None（= analysis モデル）が他ティアと同名でも
    # analysis ティアの上限に解決されるようにするため。
    for tier_model, tier_max in (
        (settings.llm_fast_model, settings.llm_fast_model_max_tokens),
        (settings.llm_analysis_model, settings.llm_analysis_model_max_tokens),
        (settings.llm_standard_model, settings.llm_standard_model_max_tokens),
        (settings.llm_deep_model, settings.llm_deep_model_max_tokens),
    ):
        if name and name == tier_model:
            return tier_max
    return settings.llm_analysis_model_max_tokens


# ---------------------------------------------------------------------------
# Reasoning モデル判定
# ---------------------------------------------------------------------------

# o 系（o1 / o3 / o4 …）と gpt-5 以降の世代（gpt-5.x / gpt-6-luna / gpt-6.1-sol …）。
# 世代を列挙すると新世代で max_tokens を送って 400 になる（2026-10-13 gpt-6 系で発生）ため、
# 「gpt-<5 以上の整数>」で判定する。
_REASONING_MODEL_PATTERNS = re.compile(
    r"^(o\d|gpt-([5-9]|[1-9]\d+)(?!\d))"
)


def _is_reasoning_model(model_name: str) -> bool:
    """モデル名が Reasoning モデルかどうかを判定する。"""
    return bool(_REASONING_MODEL_PATTERNS.match(model_name))


# ---------------------------------------------------------------------------
# メッセージ前処理（Reasoning モデル対応）
# ---------------------------------------------------------------------------

def _adapt_messages_for_model(
    messages: list[dict[str, str]],
    model_name: str,
) -> list[dict[str, str]]:
    """Reasoning モデル向けにメッセージリストを変換する。

    - ``system`` ロールを ``developer`` ロールに変換
    - 非 Reasoning モデルの場合はそのまま返す
    """
    if not _is_reasoning_model(model_name):
        return messages

    adapted: list[dict[str, str]] = []
    for msg in messages:
        if msg.get("role") == "system":
            adapted.append({"role": "developer", "content": msg["content"]})
        else:
            adapted.append(msg)
    return adapted


def _build_api_kwargs(
    model_name: str,
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
    reasoning_effort: str | None = None,
    extra_kwargs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Reasoning モデルでは temperature / max_tokens を除去し、
    代わりに max_completion_tokens を使う。
    """
    kwargs: dict[str, Any] = {}

    if _is_reasoning_model(model_name):
        # Reasoning モデル: temperature 禁止, max_tokens → max_completion_tokens
        if max_tokens is not None:
            kwargs["max_completion_tokens"] = max_tokens
        # reasoning_effort が指定されていれば付与
        if reasoning_effort is not None:
            kwargs["reasoning_effort"] = reasoning_effort
    else:
        if temperature is not None:
            kwargs["temperature"] = temperature
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens

    if extra_kwargs:
        kwargs.update(extra_kwargs)

    return kwargs


# ---------------------------------------------------------------------------
# OpenAI Adapter（内部実装）
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _get_openai_client():
    """OpenAI クライアントのシングルトンを返す。"""
    from openai import OpenAI  # ベンダ依存を本モジュール内に封じ込める

    settings = get_settings()
    if not settings.llm_api_key or settings.llm_api_key.startswith("sk-your"):
        raise EnvironmentError(
            "LLM API キーが設定されていません。"
            " .env ファイルに LLM_API_KEY=sk-... (または OPENAI_API_KEY=sk-...) を追記してください。"
        )
    return OpenAI(api_key=settings.llm_api_key)


# ---------------------------------------------------------------------------
# Gemini Adapter（内部実装）
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _get_gemini_module():
    """google-generativeai モジュールを初期化して返す。"""
    import google.generativeai as genai  # type: ignore

    settings = get_settings()
    if not settings.llm_api_key:
        raise EnvironmentError(
            "LLM API キーが設定されていません。"
            " .env ファイルに LLM_API_KEY=... (または GEMINI_API_KEY=...) を追記してください。"
        )
    genai.configure(api_key=settings.llm_api_key)
    return genai


# ---------------------------------------------------------------------------
# Google Vertex AI Adapter（google-cloud-aiplatform / vertexai SDK）
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _get_vertex_ai_client():
    """Vertex AI SDK (google-cloud-aiplatform) を初期化して返す。

    認証は以下の優先順で解決される:

    1. ``settings.google_application_credentials`` (= ``GOOGLE_APPLICATION_CREDENTIALS`` 環境変数)
       が設定されていればそのファイルを使用。Docker では ``/app/.gcp/credentials.json`` が既定。
    2. ``gcloud auth application-default login`` で生成された ADC クレデンシャル。
    3. GCE / Cloud Run 上のメタデータサーバー（サービスアカウント自動付与）。

    ``LLM_API_KEY`` / ``GEMINI_API_KEY`` は不要。
    """
    settings = get_settings()
    project = settings.gcp_project_id or settings.google_cloud_project or None
    location = settings.gcp_location or settings.google_cloud_location or "us-central1"

    # ① 認証ファイルパスを os.environ に明示セット（Google SDK が自動参照する）
    #    import より前に行うことでファイル不在を早期に検出できる。
    cred_path = settings.google_application_credentials
    if cred_path:
        if not os.path.isfile(cred_path):
            raise EnvironmentError(
                f"GOOGLE_APPLICATION_CREDENTIALS に指定されたファイルが見つかりません: {cred_path}\n"
                "  - .gcp/credentials.json が存在するか確認してください。\n"
                "  - docker-compose.yml の volumes で .gcp/ がマウントされているか確認してください。"
            )
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = cred_path
        logger.debug("GOOGLE_APPLICATION_CREDENTIALS を設定しました: %s", cred_path)

    # ② SDK インポート & Vertex AI 初期化
    #    ADC は Google SDK が GOOGLE_APPLICATION_CREDENTIALS を自動参照する。
    import vertexai  # type: ignore[import]
    import google.auth.exceptions  # type: ignore[import]

    try:
        vertexai.init(project=project, location=location)
    except google.auth.exceptions.DefaultCredentialsError as exc:
        raise EnvironmentError(
            "Vertex AI ADC が見つかりません。以下のいずれかを設定してください:\n"
            "  1. .gcp/credentials.json にサービスアカウントキーを配置\n"
            "     (GOOGLE_APPLICATION_CREDENTIALS=/app/.gcp/credentials.json)\n"
            "  2. gcloud auth application-default login を実行し ADC を生成\n"
            "  3. GCP 環境（GCE / Cloud Run）上で実行する"
        ) from exc

    logger.info(
        "Vertex AI adapter initialized (project=%s, location=%s, creds=%s)",
        project or "<ADC default>",
        location,
        cred_path or "<ADC auto>",
    )
    import vertexai as _vtx  # noqa: F811
    return _vtx


def _extract_vertex_ai_text(response: Any) -> str:
    """Vertex AI response から text parts を結合して取り出す。"""
    candidates = getattr(response, "candidates", None) or []
    if candidates:
        content = getattr(candidates[0], "content", None)
        parts = getattr(content, "parts", None) or []
        texts = [
            text
            for part in parts
            if (text := getattr(part, "text", None))
        ]
        if texts:
            return "".join(texts).strip()

    try:
        return (getattr(response, "text", "") or "").strip()
    except ValueError as exc:
        raise ValueError("Vertex AI response did not contain extractable text parts.") from exc


def _vertex_ai_generate_text(
    messages: list[dict[str, str]],
    model_name: str,
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: float | None = None,
) -> str:
    from vertexai.generative_models import GenerativeModel, GenerationConfig  # type: ignore[import]

    system_instruction, contents = _messages_to_gemini(messages)
    config_kwargs: dict[str, Any] = {}
    if temperature is not None:
        config_kwargs["temperature"] = temperature
    if max_tokens is not None:
        config_kwargs["max_output_tokens"] = max_tokens
    generation_config = GenerationConfig(**config_kwargs) if config_kwargs else None

    model = GenerativeModel(
        model_name=model_name,
        system_instruction=system_instruction,
    )
    # Vertex AI の contents は {"role": ..., "parts": [...]} 形式でそのまま使用可
    kwargs: dict[str, Any] = {"generation_config": generation_config}
    if timeout is not None:
        kwargs["request_options"] = {"timeout": timeout}

    provider_label = get_settings().llm_provider
    started = time.monotonic()
    try:
        response = model.generate_content(contents, **kwargs)
        text = _extract_vertex_ai_text(response)
    except Exception as exc:
        observe_chat(
            provider=provider_label,
            model=model_name,
            messages=messages,
            operation="chat",
            error=exc,
            started_monotonic=started,
        )
        raise
    observe_chat(
        provider=provider_label,
        model=model_name,
        messages=messages,
        operation="chat",
        response=response,
        response_text=text,
        started_monotonic=started,
    )
    return text


def _vertex_ai_generate_structured(
    messages: list[dict[str, str]],
    response_format: type[T],
    model_name: str,
) -> T:
    from vertexai.generative_models import GenerativeModel, GenerationConfig  # type: ignore[import]

    system_instruction, contents = _messages_to_gemini(messages)
    schema = _sanitize_vertex_response_schema(response_format.model_json_schema())

    model = GenerativeModel(
        model_name=model_name,
        system_instruction=system_instruction,
    )

    provider_label = get_settings().llm_provider
    started = time.monotonic()
    try:
        response = model.generate_content(
            contents,
            generation_config=GenerationConfig(
                response_mime_type="application/json",
                response_schema=schema,
            ),
        )
        raw = _extract_vertex_ai_text(response)
    except Exception as exc:
        observe_chat(
            provider=provider_label,
            model=model_name,
            messages=messages,
            operation="structured",
            schema=schema,
            error=exc,
            started_monotonic=started,
        )
        raise
    observe_chat(
        provider=provider_label,
        model=model_name,
        messages=messages,
        operation="structured",
        schema=schema,
        response=response,
        response_text=raw,
        started_monotonic=started,
    )
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Vertex AI の構造化レスポンスを JSON として解析できませんでした: {raw!r}"
        ) from exc
    return response_format.model_validate(data)


def _sanitize_vertex_response_schema(schema: Any) -> Any:
    """Vertex AI response_schema が受け付けるJSON Schemaサブセットへ寄せる。

    Pydantic v2 は Optional[int] を ``anyOf: [{type: integer}, {type: null}]``
    のように出力するが、Vertex AI SDK の Schema enum には NULL がなく
    ParseError になる。nullable は「requiredに含めない」ことで表現し、
    null 型は response_schema から除去する。
    """
    definitions = schema.get("$defs", {}) if isinstance(schema, dict) else {}

    def clean(value: Any) -> Any:
        if isinstance(value, list):
            return [clean(item) for item in value]
        if not isinstance(value, dict):
            return value

        ref = value.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            name = ref.rsplit("/", 1)[-1]
            target = definitions.get(name)
            if isinstance(target, dict):
                return clean(target)

        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if key in {"$defs", "$ref", "default"}:
                continue
            if key == "anyOf" and isinstance(item, list):
                options = [
                    clean(option)
                    for option in item
                    if not (isinstance(option, dict) and str(option.get("type", "")).lower() == "null")
                ]
                if len(options) == 1 and isinstance(options[0], dict):
                    cleaned.update(options[0])
                elif options:
                    cleaned[key] = options
                continue
            cleaned[key] = clean(item)

        if str(cleaned.get("type", "")).lower() == "null":
            cleaned.pop("type", None)
        return cleaned

    return clean(schema)


def _vertex_embeddings_usage_response(embeddings: list[Any]) -> Any:
    """Vertex AI embeddings の ``statistics.token_count`` を
    ``observe_embeddings`` が期待する ``response.usage.prompt_tokens`` 形へ変換する
    （設計書 §3.2 Vertex embeddings 行）。取り出せなければ None を返し estimator
    フォールバックへ委ねる。
    """
    try:
        total = 0
        found = False
        for e in embeddings:
            stats = getattr(e, "statistics", None)
            token_count = getattr(stats, "token_count", None) if stats is not None else None
            if token_count is not None:
                total += token_count
                found = True
        if not found:
            return None
        return types.SimpleNamespace(usage=types.SimpleNamespace(prompt_tokens=total))
    except Exception:
        return None


def _vertex_ai_generate_embeddings(
    texts: list[str],
    model_name: str,
) -> list[list[float]]:
    from vertexai.language_models import TextEmbeddingModel, TextEmbeddingInput  # type: ignore[import]

    model = TextEmbeddingModel.from_pretrained(model_name)
    inputs = [TextEmbeddingInput(text=t) for t in texts]

    provider_label = get_settings().llm_provider
    started = time.monotonic()
    try:
        embeddings = model.get_embeddings(inputs)
    except Exception as exc:
        observe_embeddings(
            provider=provider_label,
            model=model_name,
            texts=texts,
            error=exc,
            started_monotonic=started,
        )
        raise
    observe_embeddings(
        provider=provider_label,
        model=model_name,
        texts=texts,
        response=_vertex_embeddings_usage_response(embeddings),
        started_monotonic=started,
    )
    return [list(e.values) for e in embeddings]


# ---------------------------------------------------------------------------
# Gemini Vertex AI Adapter（廃止予定 / Deprecated）
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _get_gemini_vertex_module():
    """Vertex AI ADC で初期化した google-generativeai モジュールを返す。

    .. deprecated::
        この認証方式は廃止予定です。
        ``LLM_PROVIDER=google`` への移行を推奨します。

    ADC の設定手順::

        gcloud auth application-default login

    ``GOOGLE_CLOUD_PROJECT`` と ``GOOGLE_CLOUD_LOCATION`` 環境変数も参照する。
    """
    import google.auth  # type: ignore[import]
    import google.auth.exceptions  # type: ignore[import]
    import google.generativeai as genai  # type: ignore[import]

    settings = get_settings()
    location = settings.google_cloud_location or "us-central1"

    try:
        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
    except google.auth.exceptions.DefaultCredentialsError as exc:
        raise EnvironmentError(
            "Vertex AI ADC が見つかりません。\n"
            "  gcloud auth application-default login\n"
            "を実行してから再起動してください。"
        ) from exc

    genai.configure(
        credentials=credentials,
        client_options={"api_endpoint": f"{location}-aiplatform.googleapis.com"},
    )
    logger.info(
        "Gemini Vertex AI adapter initialized (project=%s, location=%s) [DEPRECATED]",
        settings.google_cloud_project or "<ADC default>",
        location,
    )
    return genai


def _messages_to_gemini(
    messages: list[dict[str, str]],
) -> tuple[str | None, list[dict[str, Any]]]:
    """OpenAI 形式メッセージを Gemini 形式 (system_instruction, contents) に変換する。

    - ``system`` → ``system_instruction`` に集約
    - ``user`` → ``role="user"``
    - ``assistant`` → ``role="model"``
    """
    system_parts: list[str] = []
    contents: list[dict[str, Any]] = []

    for msg in messages:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        
        if role == "system":
            system_parts.append(content)
        elif role == "assistant":
            # Vertex AI SDK の厳格な仕様に合わせて {"text": content} とする
            contents.append({"role": "model", "parts": [{"text": content}]})
        else:
            contents.append({"role": "user", "parts": [{"text": content}]})
            
    system_instruction = "\n\n".join(system_parts) if system_parts else None
    return system_instruction, contents


def _gemini_generate_text(
    messages: list[dict[str, str]],
    model_name: str,
    *,
    genai_module: Any,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: float | None = None,
) -> str:
    genai = genai_module
    system_instruction, contents = _messages_to_gemini(messages)
    generation_config: dict[str, Any] = {}
    if temperature is not None:
        generation_config["temperature"] = temperature
    if max_tokens is not None:
        generation_config["max_output_tokens"] = max_tokens

    model = genai.GenerativeModel(
        model_name=model_name,
        system_instruction=system_instruction,
    )
    kwargs: dict[str, Any] = {"generation_config": generation_config or None}
    if timeout is not None:
        kwargs["request_options"] = {"timeout": timeout}

    # provider ラベルは実際の設定値を使う（廃止予定の gemini-vertex も本関数を共用するため）。
    provider_label = get_settings().llm_provider
    started = time.monotonic()
    try:
        response = model.generate_content(contents, **kwargs)
    except Exception as exc:
        observe_chat(
            provider=provider_label,
            model=model_name,
            messages=messages,
            operation="chat",
            error=exc,
            started_monotonic=started,
        )
        raise
    text = (getattr(response, "text", "") or "").strip()
    observe_chat(
        provider=provider_label,
        model=model_name,
        messages=messages,
        operation="chat",
        response=response,
        response_text=text,
        started_monotonic=started,
    )
    return text


def _gemini_generate_structured(
    messages: list[dict[str, str]],
    response_format: type[T],
    model_name: str,
    *,
    genai_module: Any,
) -> T:
    genai = genai_module
    system_instruction, contents = _messages_to_gemini(messages)
    schema = response_format.model_json_schema()
    model = genai.GenerativeModel(
        model_name=model_name,
        system_instruction=system_instruction,
    )

    provider_label = get_settings().llm_provider
    started = time.monotonic()
    try:
        response = model.generate_content(
            contents,
            generation_config={
                "response_mime_type": "application/json",
                "response_schema": schema,
            },
        )
    except Exception as exc:
        observe_chat(
            provider=provider_label,
            model=model_name,
            messages=messages,
            operation="structured",
            schema=schema,
            error=exc,
            started_monotonic=started,
        )
        raise
    raw = getattr(response, "text", "") or ""
    observe_chat(
        provider=provider_label,
        model=model_name,
        messages=messages,
        operation="structured",
        schema=schema,
        response=response,
        response_text=raw,
        started_monotonic=started,
    )
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Gemini の構造化レスポンスを JSON として解析できませんでした: {raw!r}") from exc
    return response_format.model_validate(data)


def _gemini_generate_embeddings(
    texts: list[str],
    model_name: str,
    *,
    genai_module: Any,
) -> list[list[float]]:
    genai = genai_module
    provider_label = get_settings().llm_provider
    started = time.monotonic()
    # Gemini の embed_content は text 単位のためループで呼び出す。
    result: list[list[float]] = []
    try:
        for t in texts:
            resp = genai.embed_content(model=model_name, content=t)
            # resp は dict-like: {"embedding": [...]} または {"embedding": {"values": [...]}}
            emb = resp["embedding"] if isinstance(resp, dict) else getattr(resp, "embedding", None)
            if isinstance(emb, dict) and "values" in emb:
                emb = emb["values"]
            result.append(list(emb or []))
    except Exception as exc:
        observe_embeddings(
            provider=provider_label,
            model=model_name,
            texts=texts,
            error=exc,
            started_monotonic=started,
        )
        raise
    observe_embeddings(
        provider=provider_label,
        model=model_name,
        texts=texts,
        started_monotonic=started,
    )
    return result


# ---------------------------------------------------------------------------
# 公開 API: テキスト生成
# ---------------------------------------------------------------------------

def _messages_mention_json(messages: list[dict[str, Any]]) -> bool:
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        content = message.get("content", "")
        if isinstance(content, list):
            content = " ".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict)
            )
        if "json" in str(content or "").lower():
            return True
    return False


def json_mode_response_format(
    messages: list[dict[str, Any]], response_format: dict[str, Any] | None
) -> dict[str, Any] | None:
    """JSON モードの要求を OpenAI の規則に照らして通すか落とす（IK-0452）。

    ``json_object`` は messages のどこにも "JSON" の語が無いと API が 400 を返す。
    プロンプトを黙って書き換えず、要求の方を落として従来のテキスト経路に戻す
    （呼び出しを止めない）。``json_object`` 以外の値はそのまま返す。
    """
    if not isinstance(response_format, dict):
        return None
    if response_format.get("type") == "json_object" and not _messages_mention_json(messages):
        logger.warning("json_object requested without the word JSON in messages; dropping JSON mode")
        return None
    return response_format


def generate_text(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
    response_format: dict[str, Any] | None = None,
) -> str:
    """チャット補完でテキストを生成する。

    Parameters
    ----------
    messages : list[dict]
        ``[{"role": "system"|"user"|"assistant", "content": "..."}]`` 形式。
        Reasoning モデルの場合は ``system`` → ``developer`` に自動変換される。
    model : str | None
        使用するモデル名。None の場合は Settings の analysis_model を使用。
    temperature : float | None
        Reasoning モデルでは自動的に除去される。
    max_tokens : int | None
        Reasoning モデルでは max_completion_tokens に変換される。
    reasoning_effort : str | None
        Reasoning モデルの推論レベル (``"low"`` / ``"medium"`` / ``"high"``)。
    response_format : dict | None
        JSON モード（``{"type": "json_object"}``）の要求（IK-0452）。openai 経路でのみ
        API へ渡す（openai 互換 proxy もそのまま受ける）。他プロバイダ経路では無視する
        （テキストとして返り、呼び出し側の JSON 取り出しは従来どおり）。OpenAI の規則
        （messages のどこかに "JSON" の語が必要・無いと 400）を満たさない呼び出しでは
        :func:`json_mode_response_format` が要求を落とす。

    Returns
    -------
    str
        LLM のレスポンステキスト。
    """
    settings = get_settings()
    response_format = json_mode_response_format(messages, response_format)
    if model is not None:
        model_name = model
    else:
        resolved = resolve_scene_model(current_usage_context().feature)
        model_name = resolved.model
        reasoning_effort = effort_for_call(resolved, requested_effort=reasoning_effort)

    if settings.llm_provider == "gemini":
        return _gemini_generate_text(
            messages,
            model_name,
            genai_module=_get_gemini_module(),
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )

    if settings.llm_provider == "google":
        _get_vertex_ai_client()  # ADC 初期化（キャッシュ済み）
        return _vertex_ai_generate_text(
            messages,
            model_name,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )

    if settings.llm_provider == "gemini-vertex":  # 廃止予定
        return _gemini_generate_text(
            messages,
            model_name,
            genai_module=_get_gemini_vertex_module(),
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )

    client = _get_openai_client()

    adapted_messages = _adapt_messages_for_model(messages, model_name)
    api_kwargs = _build_api_kwargs(
        model_name,
        temperature=temperature,
        max_tokens=max_tokens,
        reasoning_effort=reasoning_effort,
        extra_kwargs={"response_format": response_format} if response_format else None,
    )

    started = time.monotonic()
    try:
        response = client.chat.completions.create(
            model=model_name,
            messages=adapted_messages,
            timeout=timeout,
            **api_kwargs,
        )
    except Exception as exc:
        observe_chat(
            provider=settings.llm_provider,
            model=model_name,
            messages=messages,
            operation="chat",
            error=exc,
            started_monotonic=started,
        )
        raise
    text = response.choices[0].message.content or ""
    observe_chat(
        provider=settings.llm_provider,
        model=model_name,
        messages=messages,
        operation="chat",
        response=response,
        response_text=text,
        started_monotonic=started,
    )
    return text


def generate_text_stream(
    messages: list[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
    usage_ctx: dict | None = None,
) -> Iterator[str]:
    """チャット補完を**逐次**生成する（ストリーミング Phase 3-a, 設計書 §3.1）。

    ``generate_text`` の**追加**であって置き換えではない（既存3関数は非改変 = ST7）。
    返るのは本文の差分（delta）のイテレータで、全文は内部で蓄積し観測に使う。

    Parameters
    ----------
    usage_ctx : dict | None
        U層帰属の**値渡し**（``{"feature": ..., "user_id": ..., "course_id": ...}``）。
        Starlette は同期ジェネレータを ``iterate_in_threadpool`` で回すため、
        ``next()`` ごとに別スレッドになりうる。contextvar（``usage_context``）を
        yield を跨いで開いたままにできないので、観測の**直前に開いて直後に閉じる**
        （設計書 §3.2）。呼び出し側は yield を跨がない位置でモデルを解決し、
        ``model=`` に具体名を渡す運用。

    Notes
    -----
    - openai 以外のプロバイダは v1 ではストリームを実装せず、``generate_text`` の
      結果を1個の delta として yield する（「ストリームのふり」をしない = 原則8）。
      この経路の観測は ``generate_text`` 側が既に1回行うので、ここでは記録しない。
    - openai 経路の観測は ``finally`` で必ず1回（正常終了・例外・呼び出し側の
      ``close()`` = クライアント切断のいずれでも）。``operation`` は ``"chat"`` のまま
      で、ストリームである事実は ``metadata.streamed`` に入れる（§6）。
    """
    settings = get_settings()
    if model is not None:
        model_name = model
    else:
        resolved = resolve_scene_model(current_usage_context().feature)
        model_name = resolved.model
        reasoning_effort = effort_for_call(resolved, requested_effort=reasoning_effort)

    if settings.llm_provider != "openai":
        # 非対応プロバイダ: 完成テキストを1個の delta として返す（UI のコードパスは同じ）。
        # 観測は generate_text 側が行うので、U層帰属（usage_ctx）を値渡しで再セットして
        # から呼ぶ（この generator は threadpool の別 context で再開されるため、呼び出し側の
        # usage_context は見えない = §3.2）。yield は with の外。
        _fallback_ctx = usage_context(**usage_ctx) if usage_ctx else nullcontext()
        with _fallback_ctx:
            _full_text = generate_text(
                messages,
                model=model_name,
                temperature=temperature,
                max_tokens=max_tokens,
                reasoning_effort=reasoning_effort,
                timeout=timeout,
            )
        yield _full_text
        return

    client = _get_openai_client()
    adapted_messages = _adapt_messages_for_model(messages, model_name)
    api_kwargs = _build_api_kwargs(
        model_name,
        temperature=temperature,
        max_tokens=max_tokens,
        reasoning_effort=reasoning_effort,
    )

    started = time.monotonic()
    chunks: list[str] = []
    usage_chunk = None
    error: BaseException | None = None
    aborted = False
    try:
        try:
            stream = client.chat.completions.create(
                model=model_name,
                messages=adapted_messages,
                timeout=timeout,
                stream=True,
                stream_options={"include_usage": True},
                **api_kwargs,
            )
            for chunk in stream:
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    # usage を伴う最終 chunk（include_usage）。表示には流さない。
                    if getattr(chunk, "usage", None) is not None:
                        usage_chunk = chunk
                    continue
                delta = getattr(choices[0], "delta", None)
                piece = getattr(delta, "content", None) if delta is not None else None
                if piece:
                    chunks.append(piece)
                    yield piece
        except GeneratorExit:
            # 呼び出し側の close()（クライアント切断・停止ボタン）。再送出して閉じる。
            aborted = True
            raise
        except BaseException as exc:  # noqa: BLE001 — 観測してから再送出する
            if not isinstance(exc, Exception):
                aborted = True
            else:
                error = exc
            raise
    finally:
        metadata: dict = {"streamed": True}
        if aborted:
            metadata["client_aborted"] = True
        text = "".join(chunks)
        _ctx = usage_context(**usage_ctx) if usage_ctx else nullcontext()
        with _ctx:
            observe_chat(
                provider=settings.llm_provider,
                model=model_name,
                messages=messages,
                operation="chat",
                response=usage_chunk if error is None else None,
                response_text=text if error is None else None,
                error=error,
                started_monotonic=started,
                extra_metadata=metadata,
            )


def generate_text_with_structured_output(
    messages: list[dict[str, str]],
    response_format: type[T],
    *,
    model: str | None = None,
) -> T:
    """構造化出力（Pydantic モデル）でチャット補完を行う。

    OpenAI の ``beta.chat.completions.parse`` を使用。

    Parameters
    ----------
    messages : list[dict]
        メッセージリスト。
    response_format : type[T]
        出力に期待する Pydantic モデルクラス。
    model : str | None
        使用するモデル名。

    Returns
    -------
    T
        パースされた Pydantic モデルインスタンス。
    """
    settings = get_settings()
    model_name = model if model is not None else resolve_scene_model(current_usage_context().feature).model

    if settings.llm_provider == "gemini":
        return _gemini_generate_structured(messages, response_format, model_name, genai_module=_get_gemini_module())

    if settings.llm_provider == "google":
        _get_vertex_ai_client()  # ADC 初期化（キャッシュ済み）
        return _vertex_ai_generate_structured(messages, response_format, model_name)

    if settings.llm_provider == "gemini-vertex":  # 廃止予定
        return _gemini_generate_structured(messages, response_format, model_name, genai_module=_get_gemini_vertex_module())

    client = _get_openai_client()

    adapted_messages = _adapt_messages_for_model(messages, model_name)
    schema = _safe_json_schema(response_format)

    started = time.monotonic()
    try:
        response = client.beta.chat.completions.parse(
            model=model_name,
            messages=adapted_messages,
            response_format=response_format,
        )
    except Exception as exc:
        observe_chat(
            provider=settings.llm_provider,
            model=model_name,
            messages=messages,
            operation="structured",
            schema=schema,
            error=exc,
            started_monotonic=started,
        )
        raise
    response_message = response.choices[0].message
    observe_chat(
        provider=settings.llm_provider,
        model=model_name,
        messages=messages,
        operation="structured",
        schema=schema,
        response=response,
        response_text=getattr(response_message, "content", None),
        started_monotonic=started,
    )
    return response_message.parsed


# ---------------------------------------------------------------------------
# 公開 API: Embeddings
# ---------------------------------------------------------------------------

def generate_embeddings(
    texts: list[str],
    *,
    model: str | None = None,
) -> list[list[float]]:
    """テキストリストを Embedding ベクトルに変換する。

    Parameters
    ----------
    texts : list[str]
        埋め込み対象のテキストリスト。
    model : str | None
        使用する Embedding モデル名。None の場合は Settings の embedding_model を使用。

    Returns
    -------
    list[list[float]]
        各テキストに対応する Embedding ベクトルのリスト。
    """
    if not texts:
        return []

    settings = get_settings()
    model_name = model or settings.llm_embedding_model

    if settings.llm_provider == "gemini":
        return _gemini_generate_embeddings(texts, model_name, genai_module=_get_gemini_module())

    if settings.llm_provider == "google":
        _get_vertex_ai_client()  # ADC 初期化（キャッシュ済み）
        return _vertex_ai_generate_embeddings(texts, model_name)

    if settings.llm_provider == "gemini-vertex":  # 廃止予定
        return _gemini_generate_embeddings(texts, model_name, genai_module=_get_gemini_vertex_module())

    client = _get_openai_client()

    started = time.monotonic()
    try:
        resp = client.embeddings.create(model=model_name, input=texts)
    except Exception as exc:
        observe_embeddings(
            provider=settings.llm_provider,
            model=model_name,
            texts=texts,
            error=exc,
            started_monotonic=started,
        )
        raise
    observe_embeddings(
        provider=settings.llm_provider,
        model=model_name,
        texts=texts,
        response=resp,
        started_monotonic=started,
    )
    return [e.embedding for e in resp.data]


# ---------------------------------------------------------------------------
# 公開 API: 音声文字起こし (Speech-to-Text)
# ---------------------------------------------------------------------------

def transcribe_audio(
    audio_bytes: bytes,
    filename: str = "audio.webm",
    *,
    language: str = "ja",
    model: str | None = None,
    prompt: str | None = None,
) -> str:
    """音声データをテキストに文字起こしする（ハンズフリー会話用）。

    現状 openai プロバイダのみ対応（whisper-1 / gpt-4o-mini-transcribe 等、
    ``LLM_TRANSCRIBE_MODEL`` で切替）。他プロバイダでは RuntimeError を送出する
    （呼び出し側で 503 に変換すること）。

    Parameters
    ----------
    audio_bytes : bytes
        音声データ（webm / mp4 / wav 等、拡張子は filename から判定される）。
    filename : str
        フォーマット判定用のファイル名。
    language : str
        ISO-639-1 言語コード（言語指定のハードコード禁止ルールに従い引数で受ける）。
    prompt : str | None
        聞き取りの手がかり（固有名・専門語の綴り）。None のときは API に渡さない
        （従来の呼び出しと同じ）。

    Returns
    -------
    str
        文字起こし結果テキスト（空白のみの場合は空文字列）。
    """
    settings = get_settings()
    if settings.llm_provider != "openai":
        raise RuntimeError(
            f"transcribe_audio is not supported for provider '{settings.llm_provider}'"
        )
    model_name = model or settings.llm_transcribe_model
    client = _get_openai_client()
    import io

    buf = io.BytesIO(audio_bytes)
    buf.name = filename  # openai SDK はファイル名からフォーマットを判定する

    started = time.monotonic()
    try:
        create_kwargs: dict[str, Any] = {
            "model": model_name,
            "file": buf,
            "language": language,
        }
        if prompt:
            create_kwargs["prompt"] = prompt
        resp = client.audio.transcriptions.create(**create_kwargs)
    except Exception as exc:
        observe_transcribe(
            provider="openai",
            model=model_name,
            audio_bytes_len=_safe_len(audio_bytes),
            error=exc,
            started_monotonic=started,
        )
        raise
    text = (getattr(resp, "text", "") or "").strip()
    observe_transcribe(
        provider="openai",
        model=model_name,
        audio_bytes_len=_safe_len(audio_bytes),
        started_monotonic=started,
    )
    return text


# ---------------------------------------------------------------------------
# 公開 API: Vision 構造化出力 (apparatus_semantics 等)
# ---------------------------------------------------------------------------

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"


def _detect_image_mime_type(image_bytes: bytes) -> str:
    """画像バイト列の magic bytes から MIME タイプを判別する。

    PNG / JPEG のみ判別する。判別できない場合は ``image/png`` にフォールバック
    する（呼び出し側は PNG 想定のため安全側の既定値）。
    """
    if image_bytes.startswith(_PNG_MAGIC):
        return "image/png"
    if image_bytes.startswith(_JPEG_MAGIC):
        return "image/jpeg"
    return "image/png"


def generate_structured_with_images(
    prompt: str,
    images: list[bytes],
    schema: dict,
    model: str | None = None,
) -> dict:
    """画像 + テキストプロンプトから構造化 JSON を生成する（vision 対応）。

    ``apparatus_semantics`` 等、画像を LLM に渡して構造化出力を得る用途向け。
    v1 は OpenAI 経路のみ対応する（開発ルール4に従い ``system`` ロールと
    ``temperature`` / ``max_tokens`` は使用しない。``user`` ロール1件に
    テキスト + 画像パーツをまとめる）。

    Parameters
    ----------
    prompt : str
        ``user`` ロールのテキスト部分。
    images : list[bytes]
        画像バイト列のリスト（PNG 想定。JPEG も magic bytes で判別可能）。
        base64 化して OpenAI の ``image_url`` パーツ
        (``data:<mime>;base64,...``) にする。
    schema : dict
        期待する出力の JSON Schema。OpenAI の
        ``response_format={"type": "json_schema", "json_schema": {...}}``
        にそのまま埋め込む。
    model : str | None
        使用するモデル名。None の場合は ``Settings.apparatus_llm_model``
        （未定義環境では ``"gpt-4o"``）を使用する。

    Returns
    -------
    dict
        パース済みの構造化出力。

    Raises
    ------
    NotImplementedError
        ``LLM_PROVIDER`` が ``openai`` 以外の場合。
    ValueError
        レスポンスを JSON として解析できなかった場合。
    """
    settings = get_settings()
    if settings.llm_provider != "openai":
        raise NotImplementedError(
            "apparatus vision is only supported for LLM_PROVIDER=openai"
        )

    if model is not None:
        model_name = model
    else:
        model_name = resolve_scene_model(current_usage_context().feature).model

    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for image_bytes in images:
        mime_type = _detect_image_mime_type(image_bytes)
        data_b64 = base64.b64encode(image_bytes).decode("ascii")
        content.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{mime_type};base64,{data_b64}",
                    "detail": "high",
                },
            }
        )

    messages: list[dict[str, Any]] = [{"role": "user", "content": content}]
    adapted_messages = _adapt_messages_for_model(messages, model_name)
    api_kwargs = _build_api_kwargs(
        model_name,
        extra_kwargs={
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "generate_structured_with_images_response",
                    "schema": schema,
                    "strict": False,
                },
            }
        },
    )

    client = _get_openai_client()

    started = time.monotonic()
    try:
        response = client.chat.completions.create(
            model=model_name,
            messages=adapted_messages,
            **api_kwargs,
        )
    except Exception as exc:
        observe_vision(
            provider=settings.llm_provider,
            model=model_name,
            prompt=prompt,
            image_count=_safe_len(images),
            schema=schema,
            error=exc,
            started_monotonic=started,
        )
        raise
    observe_vision(
        provider=settings.llm_provider,
        model=model_name,
        prompt=prompt,
        image_count=_safe_len(images),
        schema=schema,
        response=response,
        started_monotonic=started,
    )
    raw = response.choices[0].message.content or "{}"
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"vision 構造化レスポンスを JSON として解析できませんでした: {raw!r}"
        ) from exc


# ---------------------------------------------------------------------------
# 公開 API: messages + 単一画像 → JSON テキスト（vision・プロバイダ横断）
#
# ``equation_semantics`` の数式画像 OCR 用。既存 ``generate_structured_with_images``
# は「1本のフラットな prompt 文字列 + JSON Schema・OpenAI 限定」で、数式 OCR 側が
# 必要とする ①system/user のロール構成の保持（reasoning モデルでは developer へ
# 変換）②``response_format={"type": "json_object"}``（JSON Schema ではない）
# ③Gemini / Vertex AI 経路 を満たせない。そのため agent 側が provider SDK を
# 直接叩いており U層（llm_usage）の計測点を素通りしていた（U3 違反）。ここに
# 同じ呼び出しを移設して ``observe_vision`` を通す。
# ---------------------------------------------------------------------------

# 本経路が vision 呼び出しを実装しているプロバイダ（他は NotImplementedError）。
_JSON_VISION_PROVIDERS = ("openai", "google", "gemini-vertex", "gemini")


def _messages_prompt_text(messages: list[dict[str, Any]]) -> str:
    """観測フック用に messages のテキスト部分だけを連結する（推計の入力）。"""
    parts: list[str] = []
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        content = message.get("content", "")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
        elif content is not None:
            parts.append(str(content))
    return "\n\n".join(parts)


def _last_user_message_index(messages: list[dict[str, Any]]) -> int | None:
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].get("role") in ("user", "developer"):
            return i
    return None


def _with_gemini_image_part(
    contents: list[dict[str, Any]], image_part: Any
) -> list[dict[str, Any]]:
    """Gemini/Vertex の contents 末尾（最後の user ターン）へ画像パーツを足す。"""
    if not contents:
        return [{"role": "user", "parts": [image_part]}]
    updated = list(contents)
    last = dict(updated[-1])
    parts = list(last.get("parts") or [])
    parts.append(image_part)
    last["parts"] = parts
    updated[-1] = last
    return updated


def _openai_json_with_image(
    messages: list[dict[str, Any]],
    image_bytes: bytes,
    mime_type: str,
    model_name: str,
) -> Any:
    adapted = list(_adapt_messages_for_model(messages, model_name))
    user_idx = _last_user_message_index(adapted)
    if user_idx is None:
        adapted.append({"role": "user", "content": ""})
        user_idx = len(adapted) - 1
    # 呼び出し元の message dict を書き換えない（``_adapt_messages_for_model`` は
    # 非 reasoning モデルでは入力リストをそのまま返し、reasoning モデルでも
    # system 以外の dict を共有するため、in-place 変更は呼び出し元へ漏れる）。
    original = adapted[user_idx]
    data_b64 = base64.b64encode(image_bytes).decode("ascii")
    adapted[user_idx] = {
        **original,
        "content": [
            {"type": "text", "text": str(original.get("content", ""))},
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{mime_type};base64,{data_b64}",
                    "detail": "high",
                },
            },
        ],
    }
    api_kwargs = _build_api_kwargs(
        model_name,
        temperature=0.0,
        extra_kwargs={"response_format": {"type": "json_object"}},
    )
    return _get_openai_client().chat.completions.create(
        model=model_name,
        messages=adapted,
        **api_kwargs,
    )


def _vertex_json_with_image(
    messages: list[dict[str, Any]],
    image_bytes: bytes,
    mime_type: str,
    model_name: str,
) -> Any:
    from vertexai.generative_models import (  # type: ignore[import]
        GenerationConfig,
        GenerativeModel,
        Part,
    )

    _get_vertex_ai_client()  # ADC 初期化（キャッシュ済み）
    system_instruction, contents = _messages_to_gemini(messages)
    contents = _with_gemini_image_part(
        contents, Part.from_data(data=image_bytes, mime_type=mime_type)
    )
    return GenerativeModel(
        model_name=model_name, system_instruction=system_instruction
    ).generate_content(
        contents,
        generation_config=GenerationConfig(
            temperature=0.0,
            response_mime_type="application/json",
        ),
    )


def _gemini_json_with_image(
    messages: list[dict[str, Any]],
    image_bytes: bytes,
    mime_type: str,
    model_name: str,
) -> Any:
    genai = _get_gemini_module()
    system_instruction, contents = _messages_to_gemini(messages)
    contents = _with_gemini_image_part(
        contents,
        {
            "inline_data": {
                "mime_type": mime_type,
                "data": base64.b64encode(image_bytes).decode("ascii"),
            }
        },
    )
    return genai.GenerativeModel(
        model_name=model_name,
        system_instruction=system_instruction,
    ).generate_content(
        contents,
        generation_config={"temperature": 0.0, "response_mime_type": "application/json"},
    )


def _json_vision_response_text(provider: str, response: Any) -> str:
    if provider == "openai":
        return response.choices[0].message.content or ""
    if provider in ("google", "gemini-vertex"):
        return _extract_vertex_ai_text(response) or ""
    return getattr(response, "text", "") or ""


def generate_json_with_image(
    messages: list[dict[str, Any]],
    image_bytes: bytes,
    *,
    model: str,
    mime_type: str | None = None,
) -> str:
    """messages + 単一画像で JSON モードの生成を行い、**生テキスト**を返す。

    ``generate_structured_with_images`` との違い（両立せず別関数にした理由）:

    * メッセージのロール構成をそのまま保つ（``system`` は reasoning モデルでのみ
      ``developer`` へ変換。フラットな1本の prompt に畳まない）。
    * ``response_format`` は ``{"type": "json_object"}``（JSON Schema を渡さない）。
    * OpenAI / Vertex AI(``google``, ``gemini-vertex``) / Gemini の3経路に対応する。

    パースはしない（``str`` を返す）。呼び出し側（agent の JSON クライアント）が
    truncate 復旧付きの独自パーサを持つため、その意味論を変えないための設計。

    Parameters
    ----------
    messages : list[dict]
        ``[{"role": ..., "content": str}, ...]``。呼び出し元の dict は変更しない。
    image_bytes : bytes
        添付する画像1枚のバイト列。
    model : str
        使用するモデル名（必須。vision 経路は provider SDK を直接呼ぶため、
        モデル解決は呼び出し側（M層の ``resolve_scene_model`` 等）の責務）。
    mime_type : str | None
        画像の MIME タイプ。None なら magic bytes から判別する。

    Returns
    -------
    str
        レスポンスの生テキスト（空文字列になりうる）。

    Raises
    ------
    NotImplementedError
        ``LLM_PROVIDER`` がこの経路を実装していない場合。
    """
    settings = get_settings()
    provider = settings.llm_provider
    if provider not in _JSON_VISION_PROVIDERS:
        raise NotImplementedError(
            f"JSON vision generation is not implemented for LLM_PROVIDER={provider!r}"
        )

    resolved_mime = mime_type or _detect_image_mime_type(image_bytes)
    prompt_for_usage = _messages_prompt_text(messages)

    started = time.monotonic()
    try:
        if provider == "openai":
            response = _openai_json_with_image(messages, image_bytes, resolved_mime, model)
        elif provider in ("google", "gemini-vertex"):
            response = _vertex_json_with_image(messages, image_bytes, resolved_mime, model)
        else:  # gemini
            response = _gemini_json_with_image(messages, image_bytes, resolved_mime, model)
    except Exception as exc:
        observe_vision(
            provider=provider,
            model=model,
            prompt=prompt_for_usage,
            image_count=1,
            error=exc,
            started_monotonic=started,
        )
        raise
    observe_vision(
        provider=provider,
        model=model,
        prompt=prompt_for_usage,
        image_count=1,
        response=response,
        started_monotonic=started,
    )
    return _json_vision_response_text(provider, response)


# ---------------------------------------------------------------------------
# 公開 API: マルチターン会話（構造化出力・W層 §5 対話的検討 向けに新設）
# ---------------------------------------------------------------------------


def generate_conversation_turn(
    messages: list[dict[str, Any]],
    response_format: type[T],
    *,
    images: list[bytes] | None = None,
    model: str | None = None,
) -> T:
    """マルチターン会話の1ターンを構造化出力で実行する。

    既存 ``generate_text_with_structured_output`` はテキストのみのマルチターンに
    対応済みだが ``images`` 引数を持たず、``generate_structured_with_images`` は
    画像対応だが単発（会話履歴を持てない）。W層（要素検討ワークスペース、設計書
    §5 対話的検討）は「figure 要素は画像付きで複数ターン会話する」を必要とするため、
    両者を1本化する新規関数として追加する（既存2関数は非改変）。

    - ``messages``: 会話履歴。``[{"role": "user"|"assistant", "content": str}, ...]``
      の形式で、**最後の要素は新しい ``user`` ターンであること**（開発ルール4に従い
      ``system`` ロールは使わない）。
    - ``images``: 指定されれば最後の ``user`` メッセージへ画像パーツとして添付する
      （``generate_structured_with_images`` と同じ base64 data URL エンコード・
      ``detail="high"``）。None/空なら通常のテキストのみの構造化出力になる。
    - v1 は OpenAI 経路のみ対応（vision 対応のため。他プロバイダは
      ``NotImplementedError``。テキストのみの用途でも本関数は OpenAI 限定とし、
      ``generate_text_with_structured_output`` のマルチプロバイダ対応とは独立に保つ）。

    Returns
    -------
    T
        パースされた Pydantic モデルインスタンス（``response_format``）。
    """
    settings = get_settings()
    if settings.llm_provider != "openai":
        raise NotImplementedError(
            "generate_conversation_turn is only supported for LLM_PROVIDER=openai (v1)"
        )
    if not messages or messages[-1].get("role") != "user":
        raise ValueError("messages must be non-empty and end with a 'user' turn")

    model_name = model if model is not None else resolve_scene_model(current_usage_context().feature).model

    prepared_messages: list[dict[str, Any]] = list(messages)
    if images:
        last = prepared_messages[-1]
        content: list[dict[str, Any]] = [{"type": "text", "text": last.get("content", "")}]
        for image_bytes in images:
            mime_type = _detect_image_mime_type(image_bytes)
            data_b64 = base64.b64encode(image_bytes).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime_type};base64,{data_b64}", "detail": "high"},
                }
            )
        prepared_messages = prepared_messages[:-1] + [{"role": "user", "content": content}]

    adapted_messages = _adapt_messages_for_model(prepared_messages, model_name)
    schema = _safe_json_schema(response_format)
    client = _get_openai_client()

    # observe フックは images の有無で使い分ける（generate_structured_with_images と
    # 同じ区別。vision は画像トークン推計・image_count を持つため別の観測系にする）。
    prompt_for_observe = str(messages[-1].get("content", "")) if messages else ""

    started = time.monotonic()
    try:
        response = client.beta.chat.completions.parse(
            model=model_name,
            messages=adapted_messages,
            response_format=response_format,
        )
    except Exception as exc:
        if images:
            observe_vision(
                provider=settings.llm_provider,
                model=model_name,
                prompt=prompt_for_observe,
                image_count=_safe_len(images),
                schema=schema,
                error=exc,
                started_monotonic=started,
            )
        else:
            observe_chat(
                provider=settings.llm_provider,
                model=model_name,
                messages=messages,
                operation="structured",
                schema=schema,
                error=exc,
                started_monotonic=started,
            )
        raise

    response_message = response.choices[0].message
    response_text = getattr(response_message, "content", None)
    if images:
        observe_vision(
            provider=settings.llm_provider,
            model=model_name,
            prompt=prompt_for_observe,
            image_count=_safe_len(images),
            schema=schema,
            response=response,
            started_monotonic=started,
        )
    else:
        observe_chat(
            provider=settings.llm_provider,
            model=model_name,
            messages=messages,
            operation="structured",
            schema=schema,
            response=response,
            response_text=response_text,
            started_monotonic=started,
        )
    return response_message.parsed
