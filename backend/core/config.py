"""Episteme Graph — 設定の一元管理モジュール。

環境変数はこのモジュールに集約するのが原則で、新しい設定は必ず ``Settings`` に
フィールドとして足し、``get_settings()`` 経由で読む。pydantic-settings の
``BaseSettings`` を利用してバリデーション付きで読み込む。

**ただし現状は完全ではない**: 機能フラグや上限値など、``core`` / ``api`` の複数モジュール
に ``os.environ`` / ``os.getenv`` の直接参照が残っている（既存の残存であり、新規に増やさ
ないこと）。触る機会があれば ``Settings`` へ寄せる。

Usage::

    from core.config import get_settings

    settings = get_settings()
    print(settings.database_url)
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

import os

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """アプリケーション全体の設定。

    環境変数または ``.env`` ファイルから自動的に読み込まれる。
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # --- LLM ---
    # プロバイダ切替 (openai | gemini | google | gemini-vertex)。.env の LLM_PROVIDER で切り替える。
    # google: Vertex AI ADC 認証（google-cloud-aiplatform / vertexai SDK を使用）
    # gemini-vertex: Vertex AI ADC 認証 (廃止予定)
    llm_provider: Literal["openai", "gemini", "google", "gemini-vertex"] = Field(
        default="openai",
        validation_alias=AliasChoices("LLM_PROVIDER"),
    )
    # ベンダーニュートラルな変数名。後方互換のため OPENAI_* / GEMINI_* 環境変数も受け付ける。
    llm_api_key: str = Field(
        default="",
        validation_alias=AliasChoices(
            "LLM_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"
        ),
    )
    llm_analysis_model: str = Field(
        default="o3-mini",
        validation_alias=AliasChoices("LLM_ANALYSIS_MODEL", "OPENAI_ANALYSIS_MODEL"),
    )
    llm_embedding_model: str = Field(
        default="text-embedding-3-large",
        validation_alias=AliasChoices("LLM_EMBEDDING_MODEL", "OPENAI_EMBEDDING_MODEL"),
    )
    # 埋め込みベクトルの次元数。pgvector のスキーマと一致させる必要がある。
    # OpenAI text-embedding-3-large = 3072、Gemini text-embedding-004 = 768 など。
    llm_embedding_dim: int = Field(
        default=3072,
        validation_alias=AliasChoices("LLM_EMBEDDING_DIM"),
    )
    # IK-1191: 取り込み時に各チャンクへ学習者の言語の要約（検索の鍵）を作る言語。
    # "ja" で段 source_summary_ja が chunks.summary_ja / embedding_ja を埋め、検索は
    # 英語の本文と日本語の要約の類似度の大きい方で並べる。空文字で段を無効にする
    # （要約の無いチャンクは本文の埋め込みだけで引く）。"ja" 以外の値は無効として扱う。
    chunk_summary_language: str = Field(
        default="ja",
        validation_alias=AliasChoices("CHUNK_SUMMARY_LANGUAGE"),
    )
    # IK-1192: 学習チャットの根拠の採用の有無を、類似度の上位 K 件それぞれが問いの答えを含むかの
    # fast の判定（1 往復 1 回）で決める（core/retrieval_adoption.py）。false で従来の類似度の下限
    # （score >= 0.30）に戻す。判定の失敗・時間切れ・形式の誤りも下限に落ちる。
    chat_adoption_judge: bool = Field(
        default=True,
        validation_alias=AliasChoices("CHAT_ADOPTION_JUDGE"),
    )
    #: 判定にかける候補の数（類似度の順の上位 K 件）。
    chat_adoption_judge_k: int = Field(
        default=5,
        validation_alias=AliasChoices("CHAT_ADOPTION_JUDGE_K"),
    )
    #: 判定に渡す 1 件の本文の上限字数（1200 字では答えの文が切れた側に落ちた。E-0022）。
    chat_adoption_judge_max_chars: int = Field(
        default=2400,
        validation_alias=AliasChoices("CHAT_ADOPTION_JUDGE_MAX_CHARS"),
    )
    llm_max_retries: int = Field(
        default=3,
        validation_alias=AliasChoices("LLM_MAX_RETRIES", "EPISTEME_LLM_MAX_RETRIES"),
    )
    llm_retry_backoff_seconds: float = Field(
        default=1.5,
        validation_alias=AliasChoices("LLM_RETRY_BACKOFF_SECONDS", "EPISTEME_LLM_RETRY_BACKOFF_SECONDS"),
    )

    # --- LLM マルチモード設定 ---
    # tier モデルの解決順序は「明示 env（LLM_*_MODEL、旧名は AliasChoices）→ 上位 tier からの
    # フォールバック（standard ← LLM_ANALYSIS_MODEL / deep ← standard）→ 既定値」。
    # かつて docker-compose.yml の `${VAR:-...}` 連鎖が担っていた旧名吸収・tier 間フォール
    # バックを 2026-09-05 にここへ移設した（compose の既定値 `o3-mini` が Settings の既定を
    # 黙って上書きしていたため。モデル決定の正本は core 側に一本化する）。
    # Fast: 意図分類、フォーマット整形など軽量タスク
    llm_fast_model: str = Field(
        default="gpt-5.4-nano",
        validation_alias=AliasChoices("LLM_FAST_MODEL", "OPENAI_FAST_MODEL"),
    )
    llm_fast_effort: Literal["low", "medium", "high"] = "low"

    # Standard: 通常の対話、前提知識評価、論理構造抽出
    # 未設定時は LLM_ANALYSIS_MODEL（旧 OPENAI_ANALYSIS_MODEL）が明示されていればそれに従う。
    llm_standard_model: str = Field(
        default="gpt-5.2",
        validation_alias=AliasChoices("LLM_STANDARD_MODEL"),
    )
    llm_standard_effort: Literal["low", "medium", "high"] = "medium"

    # Deep: 深刻な誤解の訂正、複雑な数式展開、グラフ依存関係解決
    # 未設定時は standard（解決後）に従う。
    llm_deep_model: str = Field(
        default="gpt-5.2",
        validation_alias=AliasChoices("LLM_DEEP_MODEL"),
    )
    llm_deep_effort: Literal["low", "medium", "high"] = "high"

    @model_validator(mode="after")
    def _apply_tier_model_fallback_chain(self) -> "Settings":
        """standard ← analysis / deep ← standard のフォールバック（明示 env がある場合のみ）。

        env に無い tier だけを埋める。既定値どうしの関係（standard と deep はともに gpt-5.2）は
        変えない。参照する env 名は各フィールドの AliasChoices と同じ綴りに限る。
        """
        env = os.environ
        analysis_explicit = any(env.get(k) for k in ("LLM_ANALYSIS_MODEL", "OPENAI_ANALYSIS_MODEL"))
        if not env.get("LLM_STANDARD_MODEL") and analysis_explicit and self.llm_analysis_model:
            self.llm_standard_model = self.llm_analysis_model
        if not env.get("LLM_DEEP_MODEL") and (env.get("LLM_STANDARD_MODEL") or analysis_explicit):
            self.llm_deep_model = self.llm_standard_model
        return self

    # --- モデルティアごとの最大出力トークン数 ---
    # エージェント LLM 呼び出しの ``max_tokens`` は、使用モデルのティアに応じて
    # 切り替える。Fast は 400k、それ以外（Standard / Analysis / Deep）は 1M を
    # デフォルトとする。出力切断（truncation）を避けるための上限値。
    llm_fast_model_max_tokens: int = Field(
        default=128_000,
        validation_alias=AliasChoices("LLM_FAST_MODEL_MAX_TOKENS"),
    )
    llm_standard_model_max_tokens: int = Field(
        default=128_000,
        validation_alias=AliasChoices("LLM_STANDARD_MODEL_MAX_TOKENS"),
    )
    llm_analysis_model_max_tokens: int = Field(
        default=128_000,
        validation_alias=AliasChoices("LLM_ANALYSIS_MODEL_MAX_TOKENS"),
    )
    llm_deep_model_max_tokens: int = Field(
        default=128_000,
        validation_alias=AliasChoices("LLM_DEEP_MODEL_MAX_TOKENS"),
    )

    # --- 音声文字起こし（ハンズフリー会話） ---
    # openai プロバイダのみ対応（whisper-1 / gpt-4o-mini-transcribe 等）
    llm_transcribe_model: str = Field(
        default="whisper-1",
        validation_alias=AliasChoices("LLM_TRANSCRIBE_MODEL"),
    )

    # --- レクチャースライド同期 + 音声言語切替 (migration 040) ---
    # OpenAI TTS の voice。多言語対応の音声のため言語による分岐は不要（既定 "alloy"）。
    lecture_tts_voice: str = Field(
        default="alloy",
        validation_alias=AliasChoices("LECTURE_TTS_VOICE"),
    )

    # --- TensionMiningAgent (B層) — コスト制御（設計書 §8） ---
    # 1セッション（user×course×topic×日）あたりの LLM コール上限
    tension_max_calls_per_session: int = Field(
        default=3,
        validation_alias=AliasChoices("TENSION_MAX_CALLS_PER_SESSION"),
    )
    # 1ユーザー1日あたりの LLM コール上限
    tension_max_calls_per_day: int = Field(
        default=10,
        validation_alias=AliasChoices("TENSION_MAX_CALLS_PER_DAY"),
    )
    # 空文字なら fast tier（llm_fast_model）に委譲
    tension_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("TENSION_LLM_MODEL"),
    )

    # --- StructureAnchorAgent (B層) — コスト制御（tension とは独立のカウンタ） ---
    # 1セッション（user×course×topic×日）あたりの LLM コール上限
    anchor_max_calls_per_session: int = Field(
        default=3,
        validation_alias=AliasChoices("ANCHOR_MAX_CALLS_PER_SESSION"),
    )
    # 1ユーザー1日あたりの LLM コール上限
    anchor_max_calls_per_day: int = Field(
        default=10,
        validation_alias=AliasChoices("ANCHOR_MAX_CALLS_PER_DAY"),
    )
    # 空文字なら fast tier（llm_fast_model）に委譲
    anchor_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("ANCHOR_LLM_MODEL"),
    )
    # 回答末尾の帰属確認プロンプト（方法C）のセッション内提示上限（P7: 毎回出さない）
    anchor_confirm_max_per_session: int = Field(
        default=3,
        validation_alias=AliasChoices("ANCHOR_CONFIRM_MAX_PER_SESSION"),
    )

    # --- D層（Doubt Layer） — コスト制御（tension / anchor とは独立のカウンタ） ---
    # 検証スコープ候補抽出（D1-4）の 1 日あたり LLM コール上限
    doubt_scope_max_calls_per_day: int = Field(
        default=10,
        validation_alias=AliasChoices("DOUBT_SCOPE_MAX_CALLS_PER_DAY"),
    )
    # 空文字なら fast tier（llm_fast_model）に委譲
    doubt_scope_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("DOUBT_SCOPE_LLM_MODEL"),
    )
    # 暗黙前提マイニングの LLM 正規化（D2-2）の 1 日あたりコール上限
    doubt_assumption_max_calls_per_day: int = Field(
        default=10,
        validation_alias=AliasChoices("DOUBT_ASSUMPTION_MAX_CALLS_PER_DAY"),
    )
    # 空文字なら fast tier（llm_fast_model）に委譲
    doubt_assumption_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("DOUBT_ASSUMPTION_LLM_MODEL"),
    )
    # 反証条件候補抽出（SL-1, 賭け金の台帳）の 1 日あたり LLM コール上限
    # （doubt_scope / doubt_assumption とは独立のカウンタ）
    doubt_falsification_max_calls_per_day: int = Field(
        default=10,
        validation_alias=AliasChoices("DOUBT_FALSIFICATION_MAX_CALLS_PER_DAY"),
    )
    # 空文字なら fast tier（llm_fast_model）に委譲
    doubt_falsification_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("DOUBT_FALSIFICATION_LLM_MODEL"),
    )

    # --- 再構成ループ（Reconstruction Loop, R層） — item オーサリングのコスト制御 ---
    # （tension / anchor / doubt とは独立のカウンタ）
    # 1 ドキュメントあたりの自動生成 item 上限
    recon_max_items_per_document: int = Field(
        default=30,
        validation_alias=AliasChoices("RECON_MAX_ITEMS_PER_DOCUMENT"),
    )
    # item オーサリング worker の 1 日あたり LLM コール上限
    recon_max_calls_per_day: int = Field(
        default=10,
        validation_alias=AliasChoices("RECON_MAX_CALLS_PER_DAY"),
    )
    # 空文字なら fast tier（llm_fast_model）に委譲
    recon_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("RECON_LLM_MODEL"),
    )

    # --- Field Atlas 骨格エディタ AIアシスト編集（interpret / propose。P3/P4） ---
    # 1教員1日あたりの assist LLM コール上限（interpret + propose の合算）
    atlas_assist_max_calls_per_day: int = Field(
        default=60,
        validation_alias=AliasChoices("ATLAS_ASSIST_MAX_CALLS_PER_DAY"),
    )
    # 空文字なら分析 tier（llm_analysis_model）に委譲（対象特定・編集生成には精度が要る）
    atlas_assist_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("ATLAS_ASSIST_LLM_MODEL"),
    )

    # --- 横断ユーティリティ層（Admin Copilot） — コスト制御（他機能とは独立） ---
    # chat の intent 分類/応答の 1 ユーザー 1 日あたり LLM コール上限
    assistant_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("ASSISTANT_MAX_CALLS_PER_DAY"),
    )
    # 空文字なら fast tier（llm_fast_model）に委譲
    assistant_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("ASSISTANT_LLM_MODEL"),
    )

    # --- 画像読み取りパイプライン（apparatus_semantics） — コスト制御（他機能とは独立） ---
    # vision 同定に使う LLM モデル（OpenAI 経路のみ対応。§5-4）
    apparatus_llm_model: str = Field(
        default="gpt-4o",
        validation_alias=AliasChoices("APPARATUS_LLM_MODEL"),
    )
    # 1 document あたり vision 対象にする図の上限（超過分は skipped_by_limit で保持, P4）
    apparatus_max_images_per_document: int = Field(
        default=20,
        validation_alias=AliasChoices("APPARATUS_MAX_IMAGES_PER_DOCUMENT"),
    )
    # vision 呼び出しの日次上限（他機能と独立のカウンタ）
    apparatus_max_calls_per_day: int = Field(
        default=30,
        validation_alias=AliasChoices("APPARATUS_MAX_CALLS_PER_DAY"),
    )
    # 例示画像の few-shot 添付（含有承認済みのみ。既定 off — コスト・権利の両面で保守的に）
    apparatus_fewshot_images: bool = Field(
        default=False,
        validation_alias=AliasChoices("APPARATUS_FEWSHOT_IMAGES"),
    )
    # ライブラリ retrieval（凍結版のみ）の候補数
    apparatus_retrieval_top_k: int = Field(
        default=5,
        validation_alias=AliasChoices("APPARATUS_RETRIEVAL_TOP_K"),
    )
    # 図ごとの周辺本文（figure_context 収集）の最大ブロック数
    apparatus_context_max_items: int = Field(
        default=12,
        validation_alias=AliasChoices("APPARATUS_CONTEXT_MAX_ITEMS"),
    )
    # 図ごとの周辺本文（figure_context 収集）の合計文字数上限
    apparatus_context_max_chars: int = Field(
        default=6000,
        validation_alias=AliasChoices("APPARATUS_CONTEXT_MAX_CHARS"),
    )
    # --- 図解析の反復照合パイプライン（#499） ---
    # "iterative"（文脈仮説→独立観察→照合→ギャップ駆動再スキャン）| "one_shot"（旧方式）
    apparatus_analysis_mode: str = Field(
        default="iterative",
        validation_alias=AliasChoices("APPARATUS_ANALYSIS_MODE"),
    )
    # バッチ解析（document pipeline）でのギャップ駆動再スキャンの最大試行回数
    apparatus_verify_max_iterations: int = Field(
        default=3,
        validation_alias=AliasChoices("APPARATUS_VERIFY_MAX_ITERATIONS"),
    )
    # 教員指示付き再解析（同期API）での最大試行回数。応答時間を守るため既定は控えめ
    apparatus_reanalyze_max_iterations: int = Field(
        default=1,
        validation_alias=AliasChoices("APPARATUS_REANALYZE_MAX_ITERATIONS"),
    )

    # --- W層（Element Deliberation Workspace, 対話的検討） — コスト制御（他機能とは独立） ---
    # 1セッションあたりの LLM コール上限
    deliberation_max_calls_per_session: int = Field(
        default=8,
        validation_alias=AliasChoices("DELIBERATION_MAX_CALLS_PER_SESSION"),
    )
    # 1ユーザー1日あたりの LLM コール上限
    deliberation_max_calls_per_day: int = Field(
        default=40,
        validation_alias=AliasChoices("DELIBERATION_MAX_CALLS_PER_DAY"),
    )
    # 空文字なら fast tier（llm_fast_model）に委譲
    deliberation_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("DELIBERATION_LLM_MODEL"),
    )
    # 対話 grounding へ供給する同一性候補（同分野の凍結済み library_entries）の件数上限
    # （N2: 供給は事実の一覧のみで LLM に同一視を促しすぎない・apparatus_retrieval_top_k と同型）
    deliberation_identity_candidates_top_k: int = Field(
        default=5,
        validation_alias=AliasChoices("DELIBERATION_IDENTITY_CANDIDATES_TOP_K"),
    )
    # 管理画面（グラフレビュー等）の音声対話 — 1ユーザー1日あたりの音声 API コール上限
    # （STT + TTS の共通カウンタ。会話1往復で 2 コール消費する想定。共通規約
    # `docs/features/assistant_common_infra_design.md`: 同期・単発 AI にも
    # CostGate(day-only) を置く）
    deliberation_voice_max_calls_per_day: int = Field(
        default=200,
        validation_alias=AliasChoices("DELIBERATION_VOICE_MAX_CALLS_PER_DAY"),
    )

    # --- 教材図スタジオ（Teaching Figure Studio, migration 063） — コスト制御・上限 ---
    # 正本: docs/features/teaching_figure_studio_design.md §4.3
    # 空文字なら fast tier（llm_fast_model）に委譲。図の対話生成とギャップ提案で共有する
    # （同一設定キーの共有は atlas / deliberation に前例あり）
    figure_studio_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("FIGURE_STUDIO_LLM_MODEL"),
    )
    # 図の対話生成（1教員1日あたり。1図あたり数ターンの往復を想定）
    figure_studio_max_calls_per_day: int = Field(
        default=60,
        validation_alias=AliasChoices("FIGURE_STUDIO_MAX_CALLS_PER_DAY"),
    )
    # ギャップ提案の生成（1教員1日あたり。対話とは独立のカウンタ）
    figure_suggest_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("FIGURE_SUGGEST_MAX_CALLS_PER_DAY"),
    )
    # 保存できる SVG のサイズ上限（サニタイザが入力・出力の両方で検査する）
    teaching_figure_max_svg_bytes: int = Field(
        default=200_000,
        validation_alias=AliasChoices("TEACHING_FIGURE_MAX_SVG_BYTES"),
    )
    # 1トピックあたりのギャップ提案の最大件数（1コールで返させる上限）
    teaching_figure_max_suggestions: int = Field(
        default=4,
        validation_alias=AliasChoices("TEACHING_FIGURE_MAX_SUGGESTIONS"),
    )

    # --- カテゴリギャップ候補（migration 066） ---
    # 正本: docs/features/category_gap_candidates_design.md §5.1
    # 1 document あたりに保存するギャップ信号の上限（追加 LLM コールは無く、
    # landscape_placement の同一コールに相乗りする。0 で申告させない）
    landscape_gap_max_per_document: int = Field(
        default=3,
        validation_alias=AliasChoices("LANDSCAPE_GAP_MAX_PER_DOCUMENT"),
    )

    # --- 概念レジストリ（Phase 3, migration 082） ---
    # 正本: docs/features/concept_registry_design.md §6.2
    # 1 document あたりに作る同一性候補（candidate entry + identity link）の上限。
    # 追加 LLM・追加 embedding は無く（KR5）、超過分は coverage（Phase 0 の共通報告形式）で
    # 正直に報告する。0 で候補生成を止める。
    identity_candidates_max_per_document: int = Field(
        default=20,
        validation_alias=AliasChoices("IDENTITY_CANDIDATES_MAX_PER_DOCUMENT"),
    )
    # 規則 ⑤（理論モジュールの構造の一致・theory_module_layer_design.md §13.8）の上限。
    # 規則 ①〜④ の上限とは**別枠**（合算しない — ①〜④ が先に走るので、合算すると
    # 規則 ⑤ が常に予算切れになる）。0 で規則 ⑤ だけを止める。超過は coverage_modules。
    identity_module_candidates_max_per_document: int = Field(
        default=10,
        validation_alias=AliasChoices("IDENTITY_MODULE_CANDIDATES_MAX_PER_DOCUMENT"),
    )
    # 式の骨格の一致の規則（shared_library_vision_design.md §4.3・§12）の上限。規則 ①〜⑤ とは
    # **別枠**（r10 以降は 1 論文が入る「式の集まり」の数で数える）。0 でこの規則だけを止める。
    # 超過は coverage_equations。
    identity_equation_candidates_max_per_document: int = Field(
        default=10,
        validation_alias=AliasChoices("IDENTITY_EQUATION_CANDIDATES_MAX_PER_DOCUMENT"),
    )

    # --- 分野マップのベクトル係留層（VA層, migration 074） ---
    # 正本: docs/features/atlas_vector_anchoring_design.md §5
    # アンカーベクトル構築・ギャップ近傍注記の embedding バッチ回数の日次上限
    # （CostGate は in-memory。超過は fail-soft で従来動作へ縮退する — VA4）
    atlas_vector_max_calls_per_day: int = Field(
        default=50,
        validation_alias=AliasChoices("ATLAS_VECTOR_MAX_CALLS_PER_DAY"),
    )
    # 正本: 同 §6（配置の前段絞り込み）
    # ドメインごとに LLM へ閉世界提示する concept ノードの上限（0 で絞り込み無効。
    # region は常に全提示 — gap 検出の親 region 選択肢を狭めないため）
    landscape_vector_prefilter_topk: int = Field(
        default=32,
        validation_alias=AliasChoices("LANDSCAPE_VECTOR_PREFILTER_TOPK"),
    )

    # --- 標準化判定 worker（Phase S, 知識ネットワークビジョン §6） — コスト制御（他機能とは独立） ---
    # 三角測量の証拠①（LLM 事前知識）の 1 日あたり LLM コール上限
    stdpart_max_calls_per_day: int = Field(
        default=10,
        validation_alias=AliasChoices("STDPART_MAX_CALLS_PER_DAY"),
    )
    # 空文字なら fast tier（llm_fast_model）に委譲
    stdpart_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("STDPART_LLM_MODEL"),
    )

    # --- チャット型 AI 支援の共通基盤整理（正本: docs/features/assistant_common_infra_design.md） ---
    # 既定はすべて現行挙動を保存する（I1）。
    # 学習チャット本体（1リクエスト=1カウント。intent 分類〜本体を含めて1）
    learning_chat_max_calls_per_day: int = Field(
        default=300,
        validation_alias=AliasChoices("LEARNING_CHAT_MAX_CALLS_PER_DAY"),
    )
    # コースビルダーチャット（他機能とは独立のカウンタ）
    course_builder_max_calls_per_day: int = Field(
        default=100,
        validation_alias=AliasChoices("COURSE_BUILDER_MAX_CALLS_PER_DAY"),
    )
    # 原稿スタジオ rewrite（scripts.py / topics.py の両経路で同一ゲートインスタンス）
    lecture_rewrite_max_calls_per_day: int = Field(
        default=100,
        validation_alias=AliasChoices("LECTURE_REWRITE_MAX_CALLS_PER_DAY"),
    )
    # 空文字なら analysis tier（llm_analysis_model）に委譲（現行の暗黙依存を明示化, I1）
    learning_chat_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("LEARNING_CHAT_LLM_MODEL"),
    )
    # 空文字なら analysis tier（llm_analysis_model）に委譲（I1）
    course_builder_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("COURSE_BUILDER_LLM_MODEL"),
    )

    # --- JWT / Auth ---
    jwt_secret: str = "episteme-dev-secret-change-in-prod"
    admin_password: str = ""

    # --- PostgreSQL ---
    database_url: str = "postgresql://episteme:episteme@postgres:5432/episteme"

    # --- MinIO ---
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = Field(
        default="minioadmin",
        validation_alias=AliasChoices("MINIO_ACCESS_KEY", "MINIO_ROOT_USER"),
    )
    minio_secret_key: str = Field(
        default="minioadmin",
        validation_alias=AliasChoices("MINIO_SECRET_KEY", "MINIO_ROOT_PASSWORD"),
    )
    minio_public_endpoint: str = "localhost:9000"

    # --- CORS ---
    # カンマ区切りでオリジンを指定。"*" はワイルドカード（開発用デフォルト）。
    # 例: CORS_ORIGINS=https://your-subdomain.ngrok-free.app,http://localhost:3000
    cors_origins: str = Field(
        default="*",
        validation_alias=AliasChoices("CORS_ORIGINS"),
    )

    # --- Admin error log analysis ---
    # Admin 画面で保持・返却するメモリ上のログ最大件数。
    admin_error_log_max_items: int = Field(
        default=1000,
        validation_alias=AliasChoices("ADMIN_ERROR_LOG_MAX_ITEMS"),
    )

    # --- GROBID ---
    grobid_url: str = Field(
        default="http://localhost:8070",
        validation_alias=AliasChoices("GROBID_URL"),
    )

    # --- 検証シミュレーション層（SB層） ---
    # sandbox（sim-runner コンテナ）の到達先。空 = 未構成（run は常に失敗事実文・compose が設定する）
    sim_runner_url: str = Field(
        default="",
        validation_alias=AliasChoices("SIM_RUNNER_URL"),
    )
    # 1 run の上限秒数
    simulation_run_timeout_seconds: int = Field(
        default=20,
        validation_alias=AliasChoices("SIMULATION_RUN_TIMEOUT_SECONDS"),
    )
    # 空文字なら fast tier（llm_fast_model）に委譲
    simulation_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("SIMULATION_LLM_MODEL"),
    )
    # 理論プログラム生成（simulation:codegen）の 1 日あたり LLM コール上限
    simulation_codegen_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("SIMULATION_CODEGEN_MAX_CALLS_PER_DAY"),
    )
    # 配線の改訂提案（simulation:revision）の 1 日あたり LLM コール上限
    simulation_revision_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("SIMULATION_REVISION_MAX_CALLS_PER_DAY"),
    )
    # v1.1（§14.3）: 学習者が起動する生成・改訂提案の 1 日あたり LLM コール上限（本人キー・2 本で共有）
    simulation_learner_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("SIMULATION_LEARNER_MAX_CALLS_PER_DAY"),
    )

    # --- 論文の図解（PV層、docs/features/paper_visual_explainer_design.md §12） ---
    # 図の生成・独立照合のモデル（空 = analysis tier。M層の scene visual_explainer で上書き可）
    visual_explainer_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("VISUAL_EXPLAINER_LLM_MODEL"),
    )
    # 1 回の生成で作る図の上限（schema.DEFAULT_MAX_PLATES と同値が既定）
    visual_explainer_max_plates: int = Field(
        default=9,
        validation_alias=AliasChoices("VISUAL_EXPLAINER_MAX_PLATES"),
    )
    # 1 本の図解に入れる「この論文ならではの概念」の図（AI が自由に描く SVG）の上限。0 = 作らない
    visual_explainer_max_concept_plates: int = Field(
        default=3,
        validation_alias=AliasChoices("VISUAL_EXPLAINER_MAX_CONCEPT_PLATES"),
    )
    # 解析パイプラインの末尾で図解を作るか（false = ステージを飛ばす。教員の「図解を作る」は従来どおり）
    visual_explainer_pipeline_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("VISUAL_EXPLAINER_PIPELINE_ENABLED"),
    )
    # 1 日あたりの「図解を作る」操作の上限（1 回の操作で LLM は生成・作り直し・照合・指摘による作り直し・再照合の最大 5 回）
    visual_explainer_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("VISUAL_EXPLAINER_MAX_CALLS_PER_DAY"),
    )
    # 1 日あたりの読み上げ音声の生成上限（図 1 枚 = 1 回）
    visual_explainer_audio_max_calls_per_day: int = Field(
        default=60,
        validation_alias=AliasChoices("VISUAL_EXPLAINER_AUDIO_MAX_CALLS_PER_DAY"),
    )
    # --- 論文の図解の動画（同設計書 §17） ---
    # 描画コンテナ（video-renderer）の到達先。空 = 未構成（動画は作れない・compose が設定する）
    video_renderer_url: str = Field(
        default="",
        validation_alias=AliasChoices("VIDEO_RENDERER_URL"),
    )
    # 描画 1 回の上限秒数
    visual_explainer_video_timeout_seconds: int = Field(
        default=600,
        validation_alias=AliasChoices("VISUAL_EXPLAINER_VIDEO_TIMEOUT_SECONDS"),
    )
    # 1 日あたりの「動画を作る」操作の上限（1 回の操作で LLM は演出の 1 回・音声合成は音声の無い図の枚数ぶん）
    visual_explainer_video_max_calls_per_day: int = Field(
        default=10,
        validation_alias=AliasChoices("VISUAL_EXPLAINER_VIDEO_MAX_CALLS_PER_DAY"),
    )

    # --- 理論モジュールの部品の短い名前（docs/features/theory_architecture_diagram_design.md §12） ---
    # 名前の候補を作るモデル（空 = fast tier。M層の scene theory_part_names で上書き可）
    theory_part_names_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("THEORY_PART_NAMES_LLM_MODEL"),
    )
    # 1 日あたりの「名前の候補を作る」操作の上限（1 回の操作 = LLM 1 回、検査で全滅したときだけ最大 2 回）
    theory_part_names_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("THEORY_PART_NAMES_MAX_CALLS_PER_DAY"),
    )

    # --- 手法のカード: 式の手順の型の読み取り（docs/features/method_cards_design.md §21） ---
    # 型を読み取るモデル（空 = fast tier。M層の scene method_cards で上書き可）
    method_kind_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("METHOD_KIND_LLM_MODEL"),
    )
    # 1 日あたりの「手法の型を読み取る」操作の上限（1 回の操作 = 束ごとに 1 コール・最大 4 コール）
    method_kind_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("METHOD_KIND_MAX_CALLS_PER_DAY"),
    )
    # --- 手法のカード: 名前のある手法の原案（docs/features/method_cards_design.md §22.4） ---
    # 原案を作るモデル（空 = fast tier。M層の scene method_cards で上書き可）
    method_name_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("METHOD_NAME_LLM_MODEL"),
    )
    # 1 日あたりの「名前の原案を作る」操作の上限（1 回の操作 = 手順 1 つ = 1 コール）
    method_name_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("METHOD_NAME_MAX_CALLS_PER_DAY"),
    )

    # --- 攻略の型のライブラリ: 論文の攻略の読み取り（docs/features/attack_pattern_library_design.md §7.4） ---
    # 攻略を読み取るモデル（空 = fast tier。M層の scene attack_patterns で上書き可）
    attack_reading_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("ATTACK_READING_LLM_MODEL"),
    )
    # 1 日あたりの「攻略を読み取る」操作の上限（1 回の操作 = 1 コール + 修復 1 回まで）
    attack_reading_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("ATTACK_READING_MAX_CALLS_PER_DAY"),
    )

    # --- 研究者ロール（docs/features/researcher_role_design.md §12） ---
    # 教える権能を持たないアカウント（研究者）の、教材としての論文の取り込みの 1 日あたり上限（本人キー）
    researcher_upload_max_per_day: int = Field(
        default=10,
        validation_alias=AliasChoices("RESEARCHER_UPLOAD_MAX_PER_DAY"),
    )

    # --- 作業台（docs/features/workbench_design.md） ---
    # 作業台からの論文の取り込み（全ロール・本人のみ閲覧）の 1 日あたり上限（本人キー）
    workbench_upload_max_per_day: int = Field(
        default=3,
        validation_alias=AliasChoices("WORKBENCH_UPLOAD_MAX_PER_DAY"),
    )
    # 当てはまりの計算でノードを埋め込む回数の 1 日あたり上限（本人キー・1 回の計算 = 1 バッチ）
    workbench_fit_max_calls_per_day: int = Field(
        default=30,
        validation_alias=AliasChoices("WORKBENCH_FIT_MAX_CALLS_PER_DAY"),
    )
    # 反例役（POST /frames/{id}/challenges）の 1 日あたり上限（本人キー・1 回の操作 = LLM 1 回）
    workbench_challenge_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("WORKBENCH_CHALLENGE_MAX_CALLS_PER_DAY"),
    )
    # 対立する枠（POST /frames/{id}/rival）の 1 日あたり上限（本人キー・1 回の操作 = LLM 1 回 + 当てはまり 1 回）
    workbench_rival_max_calls_per_day: int = Field(
        default=10,
        validation_alias=AliasChoices("WORKBENCH_RIVAL_MAX_CALLS_PER_DAY"),
    )
    # 反例役・対立する枠のモデル（空 = fast tier。M層の scene workbench で上書き可）
    workbench_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("WORKBENCH_LLM_MODEL"),
    )

    # --- 知識の空間（docs/features/knowledge_space_design.md §4.3） ---
    # 対話（POST /api/admin/knowledge-space/talk）の 1 日あたり上限（本人キー・1 往復 = LLM 1 回）
    # 既定は声の往復に合わせて 120（knowledge_space_voice_design.md §6.1）
    knowledge_space_talk_max_calls_per_day: int = Field(
        default=120,
        validation_alias=AliasChoices("KNOWLEDGE_SPACE_TALK_MAX_CALLS_PER_DAY"),
    )
    # 声の入出力（文字起こし・読み上げで共通）の 1 日あたり上限（本人キー・対話の上限とは別。
    # knowledge_space_voice_design.md §6.4）
    knowledge_space_voice_max_calls_per_day: int = Field(
        default=200,
        validation_alias=AliasChoices("KNOWLEDGE_SPACE_VOICE_MAX_CALLS_PER_DAY"),
    )
    # 対話のモデル（空 = fast tier。M層の scene knowledge_space で上書き可）
    knowledge_space_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("KNOWLEDGE_SPACE_LLM_MODEL"),
    )

    # --- ISOM ---
    isom_output_dir: str = "output/incoming"

    # --- Google Cloud / Vertex AI ---
    # LLM_PROVIDER=google または gemini-vertex のときに参照される。
    # ADC は gcloud auth application-default login または GOOGLE_APPLICATION_CREDENTIALS で設定すること。
    gcp_project_id: str = Field(
        default="",
        validation_alias=AliasChoices("GCP_PROJECT_ID", "GOOGLE_CLOUD_PROJECT"),
    )
    gcp_location: str = Field(
        default="us-central1",
        validation_alias=AliasChoices("GCP_LOCATION", "GOOGLE_CLOUD_LOCATION"),
    )
    gcp_use_vertex_ai: bool = Field(
        default=True,
        validation_alias=AliasChoices("GCP_USE_VERTEX_AI"),
    )
    # GCP 認証ファイルの絶対パス。設定されている場合は llm.py 内で
    # os.environ["GOOGLE_APPLICATION_CREDENTIALS"] に明示的にセットする。
    # Docker では /app/.gcp/credentials.json が既定値 (docker-compose.yml 参照)。
    google_application_credentials: str = Field(
        default="",
        validation_alias=AliasChoices("GOOGLE_APPLICATION_CREDENTIALS"),
    )

    # --- Google Cloud / Vertex AI (廃止予定) ---
    # 後方互換のため残存。新規利用には gcp_project_id / gcp_location を使用すること。
    google_cloud_project: str = Field(
        default="",
        validation_alias=AliasChoices("GOOGLE_CLOUD_PROJECT"),
    )
    google_cloud_location: str = Field(
        default="us-central1",
        validation_alias=AliasChoices("GOOGLE_CLOUD_LOCATION"),
    )

    # --- Domain Cartridge ---
    # 使用するデフォルトカートリッジID。未指定時は particle_physics。
    default_cartridge_id: str = Field(
        default="particle_physics",
        validation_alias=AliasChoices("EPISTEME_DEFAULT_CARTRIDGE_ID"),
    )
    # カートリッジ定義ディレクトリを上書きしたい場合のみ指定。未指定時は backend/cartridges。
    cartridges_dir: str = Field(
        default="",
        validation_alias=AliasChoices("EPISTEME_CARTRIDGES_DIR"),
    )

    # --- Field Atlas (分野の地図) ---
    # 学習UIの地図データソース。フロント (atlas-data.js) が /api/atlas/runtime-config
    # 経由で参照する。既定 "api" (本番でモック地図が全ユーザーに出るのを構造的に防ぐ)。
    # 開発でフィクスチャを使いたい場合のみ明示的に "fixture" に設定する。
    atlas_data_source: str = Field(
        default="api",
        validation_alias=AliasChoices("ATLAS_DATA_SOURCE"),
    )

    # --- 学習チャットのストリーミング（Phase 3-a, migration 不要） ---
    # true のとき POST /api/learning/courses/{id}/topics/{tid}/chat/stream（SSE）が有効に
    # なる。既定 false = 段階導入（ST9）。off のときストリーム経路は 404 を返し、
    # フロントは従来の JSON 経路のみを使う（fail-to-current）。
    learning_chat_streaming_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("LEARNING_CHAT_STREAMING_ENABLED"),
    )

    # --- U層（LLM 使用量計測, migration 043） ---
    # false で record() を no-op に（テスト・ローカル用）
    llm_usage_tracking_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("LLM_USAGE_TRACKING_ENABLED"),
    )
    # in-memory バッファ上限。超過分は最古から破棄し dropped_events に計上する（U8）
    llm_usage_buffer_max: int = Field(
        default=1000,
        validation_alias=AliasChoices("LLM_USAGE_BUFFER_MAX"),
    )
    # バックグラウンド flusher の周期（秒）
    llm_usage_flush_interval_seconds: float = Field(
        default=10.0,
        validation_alias=AliasChoices("LLM_USAGE_FLUSH_INTERVAL_SECONDS"),
    )
    # この件数到達で flusher を即時起こす
    llm_usage_flush_batch: int = Field(
        default=100,
        validation_alias=AliasChoices("LLM_USAGE_FLUSH_BATCH"),
    )
    # モデル単価表 (JSON) のパス。空なら cost_usd は常に null（U7: 価格をハードコードしない）
    llm_price_table_path: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_PRICE_TABLE_PATH"),
    )

    # --- 論文ディスカバリー層 Phase 3（正本: docs/features/paper_discovery_design.md §6） ---
    # 候補の関連度ランキング（embedding 1バッチ = 1コール）の1日あたり上限。
    # 上限到達は失敗ではなく「新着順で表示する」への fail-soft（検索自体は成立させる）。
    discovery_ranking_max_calls_per_day: int = Field(
        default=100,
        validation_alias=AliasChoices("DISCOVERY_RANKING_MAX_CALLS_PER_DAY"),
    )
    # 引用グラフによる第2の候補供給源（Semantic Scholar）のオプトイン。
    # 既定 off — 外部 API の追加は SYSTEM_ADMIN の明示設定で有効化する（設計書 §6）。
    discovery_citation_source_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("DISCOVERY_CITATION_SOURCE_ENABLED"),
    )

    # --- 論文レーダー（正本: docs/features/paper_radar_design.md §5.6） ---
    # 起点論文と候補の比較分析（1リクエスト = 1コール）の1日あたり上限（教員ごと）。
    # 上限到達は 429 + 事実文（数値を返さない）。検索・帯分けとは独立のカウンタで、
    # 帯分けの embedding は既存 DISCOVERY_RANKING_MAX_CALLS_PER_DAY を共有する。
    discovery_compare_max_calls_per_day: int = Field(
        default=20,
        validation_alias=AliasChoices("DISCOVERY_COMPARE_MAX_CALLS_PER_DAY"),
    )
    # 比較分析のモデル。空文字なら fast tier（llm_fast_model）に委譲。
    discovery_compare_llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("DISCOVERY_COMPARE_LLM_MODEL"),
    )

    # --- コーパスを補う論文（正本: docs/features/corpus_complement_design.md §6） ---
    # レンズA「地図の薄い領域」: 生きた配置の distinct document 数がこの値**以下**の
    # concept ノードを「薄い」とみなす（0 = 未配置のみ）。件数は DTO に出さない（CC4）。
    discovery_complement_thin_max_documents: int = Field(
        default=1,
        validation_alias=AliasChoices("DISCOVERY_COMPLEMENT_THIN_MAX_DOCUMENTS"),
    )
    # レンズC「基盤論文」: 候補として浮上させる最低の「引用している取り込み済み論文」数
    # （カテゴリギャップ候補の MIN_DOCUMENTS_FOR_CANDIDATE と同じ思想 — 反復した信号だけ）。
    discovery_foundation_min_citing_seeds: int = Field(
        default=2,
        validation_alias=AliasChoices("DISCOVERY_FOUNDATION_MIN_CITING_SEEDS"),
    )
    # レンズC: 1回の教員操作で新たに参照リストを取りに行くシード論文数の上限
    # （3秒スロットル × この件数が体感待ち時間。残りは次の操作で続きを読む）。
    discovery_foundation_fetch_per_call: int = Field(
        default=5,
        validation_alias=AliasChoices("DISCOVERY_FOUNDATION_FETCH_PER_CALL"),
    )
    # レンズC: 参照リストのキャッシュ（paper_discovery_reference_cache）を新鮮とみなす日数。
    discovery_reference_cache_ttl_days: int = Field(
        default=30,
        validation_alias=AliasChoices("DISCOVERY_REFERENCE_CACHE_TTL_DAYS"),
    )
    # 論文レーダー / 発見層: arXiv メタデータ（タイトル・要旨・カテゴリ）のキャッシュ
    # （paper_discovery_arxiv_metadata_cache）を新鮮とみなす日数。外部事実の写しで、
    # 教員の一連の操作あたりの arXiv API 呼び出しを最大2回に抑える（2026-09-14 オーナー指示）。
    discovery_arxiv_metadata_ttl_days: int = Field(
        default=30,
        validation_alias=AliasChoices("DISCOVERY_ARXIV_METADATA_TTL_DAYS"),
    )
    # arXiv API が HTTP 429 を返したあと、この秒数の間は本アプリから arXiv API を
    # **呼ばずに** 混雑の事実文で返す（リトライではなく抑制。PD7 と衝突しない）。
    # 429 中に人が操作するたびにブロック窓が延びる循環を断つための値。0 = 抑制なし。
    arxiv_rate_limit_cooldown_seconds: int = Field(
        default=600,
        validation_alias=AliasChoices("ARXIV_RATE_LIMIT_COOLDOWN_SECONDS"),
    )

    # --- 論文のライセンス（paper_license_design.md・migration 113） ---
    # arXiv から論文を取得するとき、ライセンスを arXiv の OAI-PMH に 1 回問い合わせて
    # 論文の行に残す。false にすると問い合わせず「未確認」で受理する（後付けで埋められる）。
    arxiv_license_check_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("ARXIV_LICENSE_CHECK_ENABLED"),
    )
    # 後付け（既存の論文のライセンスを埋める操作）が 1 回の要求で問い合わせる上限。
    arxiv_license_backfill_per_call: int = Field(
        default=10,
        validation_alias=AliasChoices("ARXIV_LICENSE_BACKFILL_PER_CALL"),
    )

    # --- A層パイプライン: rhetorical_role の入力上限（P0-1） ---
    # 役割判定にかける body_paragraph ブロック数の上限。**0 = 上限なし（既定）**。
    # かつて input_builder に 64 がハードコードされ、936 ブロックの論文で 6.8% しか
    # 役割判定されず、構造化層の網羅性が事故で決まっていた（F-1）。上限を敷く運用だけが
    # 明示的に値を入れる。上限がある場合も先頭切り捨てではなく節単位の層化サンプリングで
    # 配分し、取りこぼしは summary_stats["coverage"] に必ず報告される。
    # ※値の正本は env そのもの。A層 agent は src/backend の依存方向の制約でこの Settings を
    #   読めないため、input_builder が同じ env を直接読む（ここは宣言・文書化のための定義）。
    rhetorical_role_max_blocks: int = Field(
        default=0,
        validation_alias=AliasChoices("RHETORICAL_ROLE_MAX_BLOCKS"),
    )

    # --- A層パイプライン: 他ステージの入力上限（P0-1 と同じ是正・2026-09-19） ---
    # いずれも **0 = 上限なし（既定）**。上限を敷く運用だけが明示的に値を入れる。
    # 上限がある場合も先頭切り捨てではなく節単位の層化サンプリング
    # （`src/episteme_graph/agents/stratified_sampling.py`）で配分し、取りこぼしは
    # stage_outputs の `coverage` に必ず報告される。
    # ※値の正本は env そのもの（A層 agent は src/backend の依存方向の制約でこの
    #   Settings を読めないため、各 input_builder が同じ env を直接読む）。

    # claim_qualification: 採否判定にかける span 数の上限。かつて 96 がハードコード
    # され、文書順の先頭 96 span で打ち切られていたため、結論・限界の節が 1 件も
    # claim 化されない論文があった。
    claim_qualification_max_spans: int = Field(
        default=0,
        validation_alias=AliasChoices("CLAIM_QUALIFICATION_MAX_SPANS"),
    )

    # equation_semantics: 式候補（display の equation_block + inline 数式）数の上限。
    # かつて 64 がハードコードされ、実測 10 本中 8 本が**ちょうど 64**で切れていた。
    equation_semantics_max_equations: int = Field(
        default=0,
        validation_alias=AliasChoices("EQUATION_SEMANTICS_MAX_EQUATIONS"),
    )

    # equation_semantics: inline 数式候補（本文中の `x = 1` 等を正規表現で拾う弱い
    # 候補）だけの上限。**既定 32**（0 = 上限なし）。display の式ブロックは上限なしの
    # ままで、1 件 1 LLM コールを消費する inline 側だけを抑える。打ち切りは coverage の
    # 理由コード `max_inline_equations` に必ず出る。
    equation_semantics_max_inline_equations: int = Field(
        default=32,
        validation_alias=AliasChoices("EQUATION_SEMANTICS_MAX_INLINE_EQUATIONS"),
    )

    # paper_skeleton: 骨格判断に見せる level-1 節数の上限。かつて 12 がハードコード
    # され、先頭 12 節しか見せていなかった（付録は従来どおり対象外）。
    paper_skeleton_max_sections: int = Field(
        default=0,
        validation_alias=AliasChoices("PAPER_SKELETON_MAX_SECTIONS"),
    )

    # dsl_linking / component_assembly: 1 コールの入力に載せる素材の上限（文脈サンプリング）。
    # 上の各ステージと違い**既定で上限がある**（0 = 上限なし）。中心命題・支持構造が参照する
    # 主張と、載せた DSL の辺の両端のノードは、上限に数えず必ず載せる（IK-1460 / IK-1469）。
    dsl_linking_max_claims: int = Field(
        default=48,
        validation_alias=AliasChoices("DSL_LINKING_MAX_CLAIMS"),
    )
    component_assembly_max_claims: int = Field(
        default=48,
        validation_alias=AliasChoices("COMPONENT_ASSEMBLY_MAX_CLAIMS"),
    )
    component_assembly_max_equations: int = Field(
        default=24,
        validation_alias=AliasChoices("COMPONENT_ASSEMBLY_MAX_EQUATIONS"),
    )
    component_assembly_max_dsl_nodes: int = Field(
        default=48,
        validation_alias=AliasChoices("COMPONENT_ASSEMBLY_MAX_DSL_NODES"),
    )
    component_assembly_max_dsl_edges: int = Field(
        default=64,
        validation_alias=AliasChoices("COMPONENT_ASSEMBLY_MAX_DSL_EDGES"),
    )

    # --- M層（LLM モデル選択, core/llm_policy.py） ---
    # モデルカタログ (JSON) のパス。空/不在/パース不能なら catalog_models() は空リスト
    # を返す（M4: 選択肢を捏造しない）。正本: docs/features/llm_model_selection_design.md §5
    llm_model_catalog_path: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_MODEL_CATALOG_PATH"),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Settings のシングルトンを返す。"""
    return Settings()
