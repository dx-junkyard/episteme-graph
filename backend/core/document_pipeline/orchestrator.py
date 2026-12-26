"""8 agent pipeline orchestrator (issue #226, #266).

PDF/TeX archive → DocumentStructure → SourceChunking → SourceEmbedding → PaperSkeleton →
RhetoricalRole → ClaimQualification → EquationSemantics → ThesisReconstruction →
DSLLinking → DSLEmbedding → ComponentAssembly → ComponentGraph →
CoursMapping → Blueprint → ExportValidation → Persist → Completed

Tier 3-19 (アーキテクチャ整理): 26 ステージがかつて ``run_document_pipeline`` 1関数に
インライン展開されていた（~1,400行）。現在は ``PipelineContext``（ステージ間で受け渡す
状態を1箇所に集約するデータ構造）+ ``PipelineStageDef`` のリスト（各ステージの実行本体
への参照）+ 薄いランナーループに分解してある。挙動保存を最優先し、各ステージの
artifact/resume/report/finish_target_stage の呼び出し順序・payload・非致命/致命の
分岐は元のコードと完全に同一。ステージごとの逸脱（options ゲート・非同期側の post
処理・resume 経路の違い等）が大きいため、無理な共通テンプレート化はせず
``_stage_<name>(ctx) -> bool``（True = target_stage で停止）という「本体を1関数に
括り出す」形を全ステージで採用している（一部の between-stage 決定論的後処理は
``_hook_*`` として PIPELINE_STAGES に無い独立ステップにしてある）。
"""
from __future__ import annotations

import copy
import inspect
import logging
import os
import tempfile
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from core.llm_policy import (
    SCENE_PIPELINE,
    SCENE_PIPELINE_VISION,
    SOURCE_RUN_OVERRIDE,
    model_override,
    resolve_scene_model,
)
from core.llm_usage.context import bind_usage_context, set_current_feature
from core.llm_usage.run_failures import LLM_FAILURES_KEY
from core.llm_worker.cost_gate import CostGate, today_str
from episteme_graph.agents.coverage_report import (
    COVERAGE_REPORT_KEY,
    build_coverage_report,
    is_coverage_report,
)
from core.theory_modules import build_theory_module_records
from core.theory_modules.schema import RULE_VERSION as THEORY_MODULE_RULE_VERSION

from .chunk_summary import summarize_document_chunks
from .chunk_summary import summary_language as chunk_summary_language
from .chunker import build_source_chunks
from .dsl_text import dsl_result_to_search_text
from .persistence import (
    _claim_legacy_keys,
    get_active_analysis_run_id,
    get_latest_analysis_run,
    get_run_artifact_times,
    set_active_analysis_run,
    load_source_chunk_index,
    delete_component_graph,
    equation_stable_key_map,
    load_stored_component_graph_json,
    persist_component_graph,
    persist_components,
    persist_document_embedding,
    persist_equation_previews_to_chunks,
    persist_knowledge_objects,
    persist_learning_units,
    persist_qualified_claims,
    persist_source_chunks,
    persist_theory_modules,
    upsert_analysis_run,
)
from .tex_archive import build_structure_from_tex_archive

logger = logging.getLogger(__name__)

ARTIFACTS_KEY = "_artifacts"

# ---------------------------------------------------------------------------
# M層（LLM モデル選択）Phase 2: run 単位のステージ別モデル上書き + 使用モデルの記録。
# 正本設計: docs/features/llm_model_selection_design.md §3/§8/§10 Phase 2。
#
# ``run_document_pipeline`` はスレッドを起こさず全ステージを同一スレッドで順に
# 実行する（本モジュールに Thread/asyncio 系の生成は無い）ため、
# ``core.llm_policy.model_override`` の contextvar はそのままステージ内の
# ``generate_*`` 呼び出しへ伝播する。ステージ関数の中身は変更せず、
# ``_PIPELINE_STEPS`` を回すランナーループの1箇所だけで override を張る。
# ---------------------------------------------------------------------------

STAGE_MODELS_KEY = "_stage_models"

# IK-0710: ステージ内チェックポイントの置き場（``{stage: agent が決めた形の状態}``）。
# 進捗の ``stage_outputs[stage]`` には載せない（タスクのポーリング応答に展開されるため）。
# ``_`` 始まりなので coverage の欠落走査の対象外。ステージ完了時に当該ステージ分を外す。
STAGE_CHECKPOINTS_KEY = "_stage_checkpoints"

# ---------------------------------------------------------------------------
# ステージ属性の語彙（`PipelineStageDef` の宣言フィールド）。
#
# 「このステージは LLM を呼ぶのか」の判定はかつて LLM_STAGE_NAMES /
# report_start の unit 指定 / docs の種別列の3箇所に散っており、互いに食い違って
# いた（docs/architecture/doc_review_findings_2026-08-13.md の 7-1）。現在は
# `_PIPELINE_STEPS` の各 `PipelineStageDef` が事実を宣言し、判定用の集合
# （`LLM_STAGE_NAMES` / `LLM_CALLING_STAGE_NAMES` / `VISION_STAGE_NAMES`）は
# すべてそこから導出する（正本は1箇所 = `_PIPELINE_STEPS`）。
# ---------------------------------------------------------------------------

LLM_KIND_NONE = "none"
LLM_KIND_TEXT = "text"
LLM_KIND_VISION = "vision"
LLM_KIND_EMBEDDING = "embedding"

LLM_KINDS = frozenset({
    LLM_KIND_NONE,
    LLM_KIND_TEXT,
    LLM_KIND_VISION,
    LLM_KIND_EMBEDDING,
})

# `report_start(..., unit=...)` に渡される進捗単位の語彙。`PipelineStageDef.progress_unit`
# は実呼び出しの**宣言**（静的照合専用）で、report_start 自体は各ステージ本体が
# リテラルで呼ぶ（呼び出しを 1 文字も変えない）。unit は「入力の単位」の意味論であって
# LLM-ness を表さないため、llm_kind から導出しない（例: rhetorical_role は LLM ステージ
# だが unit="blocks"）。
PROGRESS_UNITS = frozenset({
    "blocks",
    "builder",
    "chunks",
    "document",
    "embedding",
    "equations",
    "gate",
    "llm_call",
    "spans",
    "tables",
})

# 判定用の集合は `_PIPELINE_STEPS` の直後（モジュール後方）で導出する。
# `LLM_STAGE_NAMES` / `_LLM_STAGE_NAMES`（後方互換エイリアス）/
# `LLM_CALLING_STAGE_NAMES` / `VISION_STAGE_NAMES` の定義はそこを参照。


def _resolve_stage_override_model(stage_name: str | None, effective_options: dict) -> str | None:
    """``effective_options["models"]`` から stage 単位の run override モデルを引く。

    解決順: ``pipeline:{stage_name}`` → (``VISION_STAGE_NAMES`` のステージだけ
    ``pipeline.vision``、それ以外は ``pipeline``)。どちらにも一致しなければ
    None を返す（override なし = 従来どおり env/tier 既定へフォールバックする）。
    between-stage の決定論的後処理フック（``stage_name is None``）は対象外。
    """
    if not stage_name:
        return None
    models = effective_options.get("models")
    if not isinstance(models, dict):
        return None
    candidate = models.get(f"pipeline:{stage_name}")
    if isinstance(candidate, str) and candidate.strip():
        return candidate.strip()
    fallback_key = SCENE_PIPELINE_VISION if stage_name in VISION_STAGE_NAMES else SCENE_PIPELINE
    candidate = models.get(fallback_key)
    if isinstance(candidate, str) and candidate.strip():
        return candidate.strip()
    return None


def _stage_artifact_indicates_llm_skip(artifact_value: Any) -> bool:
    """このステージが（実行はされたが）LLM 呼び出しをしなかったことを示す既知の
    placeholder かどうかを判定する。``apparatus_semantics`` の
    ``skipped_by_option`` / ``contextual_explanation`` の ``skipped_by_limit``・
    ``llm_calls == 0``（対象要素が無い/日次上限で0回だった場合を含む）を検出する。
    """
    if isinstance(artifact_value, dict):
        if artifact_value.get("skipped_by_option") or artifact_value.get("skipped_by_limit"):
            return True
        if artifact_value.get("llm_calls") == 0:
            return True
    return False


def _attach_coverage(
    payload: dict,
    *,
    population: int,
    processed: int,
    reasons: list[str] | tuple[str, ...] | None = None,
    unit: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict:
    """ステージの done payload に「取りこぼしの量」報告を additive で足す（P0-10 / F-18）。

    形式の正本は ``episteme_graph.agents.coverage_report.build_coverage_report``。
    orchestrator 内で ``coverage`` キーを組み立てるのは**この関数だけ**にして、
    ステージごとに自前 dict を書かない（ガードレール
    ``backend/tests/test_pipeline_coverage_report.py`` が構造的に固定する）。

    既存キー（``truncated_count`` / ``skipped_by_limit`` / ``unplaced_domains`` 等）は
    一切変更せず、読み手が段階的に移行できるようにする（後方互換）。

    呼び出し規約:
    - **今回の入力から母集合をでっち上げない**。resume で artifact を再利用した
      ステージは、**前回 run の artifact から導ける事実だけ**を報告し、
      ``details["source"] = "artifact"`` を必ず添えて「前回 run 由来」と明示する
      （導けないなら足さない）。
    - 母集合・処理数が事実として導けないステージには足さない（でっち上げない）。
    - 報告の組み立てで例外を出してステージを落とさない（fail-soft）。
    """
    try:
        payload[COVERAGE_REPORT_KEY] = build_coverage_report(
            population=population,
            processed=processed,
            reasons=reasons,
            unit=unit,
            details=details,
        )
    except Exception:  # pragma: no cover - 防御的（報告でステージを止めない）
        logger.warning("failed to build coverage report (non-fatal)", exc_info=True)
    return payload


#: resume で artifact を再利用したステージの coverage に必ず添える印。
#: 「今回の入力から数え直した母集合」ではなく「前回 run の記録から導いた事実」。
_COVERAGE_SOURCE_ARTIFACT = {"source": "artifact"}


#: 作り直し（start_stage 指定）の開始点と時刻を run の stage_outputs に残すキー（IK-1446）。
RESTART_KEY = "restart"


def stale_stages_after_restart(marker: Any, artifact_times: Any, stage_order: dict[str, int]) -> list[str]:
    """作り直しの開始点以降で、作り直しの開始より前に作られた成果の stage を、パイプラインの順で返す。

    ``marker`` = ``{"start_stage", "started_at"}``（:data:`RESTART_KEY`）。印が無い・読めない・
    時刻が取れないときは空（従来どおり全部再利用）。純関数。
    """
    if not isinstance(marker, dict) or not isinstance(artifact_times, dict):
        return []
    start = marker.get("start_stage")
    if start not in stage_order:
        return []
    try:
        started_at = datetime.fromisoformat(str(marker.get("started_at") or ""))
    except ValueError:
        return []
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    stale: list[str] = []
    for stage, when in artifact_times.items():
        if stage_order.get(stage, -1) < stage_order[start] or not isinstance(when, datetime):
            continue
        moment = when if when.tzinfo is not None else when.replace(tzinfo=timezone.utc)
        if moment < started_at:
            stale.append(stage)
    return sorted(stale, key=lambda name: stage_order[name])


def _coverage_details(base: dict[str, Any] | None, *, resumed: bool) -> dict[str, Any]:
    """coverage の ``details`` を組み立てる（resume なら出所を明示する）。"""
    details = dict(base or {})
    if resumed:
        details.update(_COVERAGE_SOURCE_ARTIFACT)
    return details


def _attach_existing_coverage(payload: dict, report: Any, *, resumed: bool) -> dict:
    """A層 agent が既に組み立てた coverage を stage payload に移す。

    agent の ``summary_stats`` に coverage が入って来る（rhetorical_role /
    claim_qualification）ステージ用。数値は agent が出した事実のまま触らず、
    resume のときだけ ``details.source = "artifact"``（前回 run 由来）を足す。
    """
    if not is_coverage_report(report):
        return payload
    return _attach_coverage(
        payload,
        population=report.get("population", 0),
        processed=report.get("processed", 0),
        reasons=report.get("reasons") or [],
        unit=report.get("unit"),
        details=_coverage_details(report.get("details"), resumed=resumed),
    )


def _restamp_resumed_coverage(payload: dict, *, resumed: bool) -> dict:
    """payload に載っている coverage に、resume なら前回 run 由来の印を足す。"""
    if not resumed:
        return payload
    return _attach_existing_coverage(
        payload, payload.get(COVERAGE_REPORT_KEY), resumed=True
    )


def _input_builder_for(ctx: Any, agent_key: str, probe: str) -> Any | None:
    """ステージ agent の input_builder を取り出す（fail-soft）。

    coverage の母集合は「その agent が何を入力にし得たか」なので、上限の値・選抜規則を
    orchestrator に写経せず A層の input_builder に聞く（二重管理の防止）。

    ``probe`` は必要なメソッド名。注入された agent（テスト用モックなど）がそれを
    持たない場合は A層の既定 input_builder を直接作って使う — 母集合の計算は LLM を
    呼ばない純粋な処理なので、agent の差し替えで報告が消えるのは正直さの後退になる。
    """
    try:
        agent_class = (getattr(ctx, "agent_classes", None) or {}).get(agent_key)
        if agent_class is not None:
            builder = getattr(_instantiate(agent_class), "_input_builder", None)
            if builder is not None and hasattr(builder, probe):
                return builder
    except Exception:  # pragma: no cover - 防御的（agent の生成で報告を落とさない）
        logger.warning("failed to instantiate %s for coverage", agent_key, exc_info=True)
    try:
        factory = _DEFAULT_INPUT_BUILDERS.get(agent_key)
        return factory() if factory else None
    except Exception:  # pragma: no cover - 防御的（報告でステージを止めない）
        logger.warning("failed to resolve input builder for %s", agent_key, exc_info=True)
        return None


def _default_paper_skeleton_input_builder() -> Any:
    from episteme_graph.agents.paper_skeleton.input_builder import SkeletonInputBuilder

    return SkeletonInputBuilder()


def _default_equation_semantics_input_builder() -> Any:
    from episteme_graph.agents.equation_semantics.input_builder import (
        EquationSemanticsInputBuilder,
    )

    return EquationSemanticsInputBuilder()


def _default_thesis_input_builder() -> Any:
    from episteme_graph.agents.thesis_reconstruction.input_builder import (
        ThesisReconstructionInputBuilder,
    )

    return ThesisReconstructionInputBuilder()


def _default_dsl_linking_input_builder() -> Any:
    from episteme_graph.agents.dsl_linking.input_builder import DSLLinkingInputBuilder

    return DSLLinkingInputBuilder()


def _default_component_assembly_input_builder() -> Any:
    from episteme_graph.agents.component_assembly.input_builder import (
        ComponentAssemblyInputBuilder,
    )

    return ComponentAssemblyInputBuilder()


_DEFAULT_INPUT_BUILDERS: dict[str, Any] = {
    "PaperSkeletonAgent": _default_paper_skeleton_input_builder,
    "EquationSemanticsAgent": _default_equation_semantics_input_builder,
    "ThesisReconstructionAgent": _default_thesis_input_builder,
    "DSLLinkingAgent": _default_dsl_linking_input_builder,
    "ComponentAssemblyAgent": _default_component_assembly_input_builder,
}


def _attach_claim_input_coverage(
    ctx: "PipelineContext", payload: dict, agent_key: str, *, resumed: bool
) -> dict:
    """主張を入力に載せる後段ステージの「渡さなかった主張」を coverage で報告する（IK-1460）。"""
    builder = _input_builder_for(ctx, agent_key, "compute_input_coverage")
    if builder is None or getattr(ctx, "qualified", None) is None:
        return payload
    try:
        extra: dict = {}
        if agent_key == "ComponentAssemblyAgent":
            # 式・DSL の落とした分も合算する（IK-1469）。DSLLinkingAgent はこの引数を受けない。
            extra = {
                "equations": getattr(ctx, "equations", None),
                "dsl": getattr(ctx, "dsl", None),
            }
        base_kwargs = {
            "thesis": getattr(ctx, "thesis", None),
            "claim_objects": getattr(ctx, "claim_objects", None),
        }
        try:
            facts = builder.compute_input_coverage(ctx.qualified, **base_kwargs, **extra)
        except Exception:
            if not extra:
                raise
            # 式・DSL の合算に失敗しても、主張だけの報告は落とさない（fail-soft）。
            logger.warning("failed to merge material coverage for %s", agent_key, exc_info=True)
            facts = builder.compute_input_coverage(ctx.qualified, **base_kwargs)
        details = dict(facts.get("details") or {})
        materials = details.pop("materials", None)
        if isinstance(materials, dict):
            # details に件数を入れない（coverage_report の規律）。種別ごとの理由だけ残す。
            details["material_reasons"] = {
                kind: list((row or {}).get("reasons") or []) for kind, row in materials.items()
            }
        facts = {**facts, "details": details}
    except Exception:  # pragma: no cover - 防御的（報告でステージを止めない）
        logger.warning("failed to compute %s coverage", agent_key, exc_info=True)
        return payload
    return _attach_coverage(
        payload,
        population=facts["population"],
        processed=facts["processed"],
        reasons=facts["reasons"],
        unit=facts["unit"],
        details=_coverage_details(facts.get("details"), resumed=resumed),
    )


def _blocks_of_type(structure: Any, block_type: str) -> list[Any]:
    """``document_structure`` の blocks から指定 block_type だけを取り出す。

    coverage の母集合（式ブロック数・caption ブロック数）を数えるためのごく薄い
    ヘルパ。structure が無い / blocks を持たない場合は空リスト（fail-soft）。
    """
    blocks = getattr(structure, "blocks", None) or []
    try:
        return [b for b in blocks if getattr(b, "block_type", None) == block_type]
    except Exception:  # pragma: no cover - 防御的
        return []


# contextual_explanation stage (hierarchical_context_explanation_design.md §5.1):
# a single process-lifetime CostGate for the daily LLM-call budget, matching
# figure_reanalysis.py's "CostGate + resolve_model only" partial-adoption of the
# core/llm_worker/ skeleton (this stage's own agent lives in
# episteme_graph.agents.contextual_explanation and is off-limits to edit here;
# only the orchestrator-level cost gate belongs in this module).
_ctxexpl_cost_gate = CostGate()

# discuss_opening stage (discuss_opening_authoring_design.md §4.1): same
# partial-adoption of the core/llm_worker/ skeleton as contextual_explanation —
# a single process-lifetime CostGate for the daily LLM-call budget
# (``DISCUSS_OPENING_MAX_CALLS_PER_DAY``). The repair loop / JSON client live in
# the agent (episteme_graph.agents.discuss_opening), which delegates to
# core/llm_worker/ as its 8th consumer.
_discuss_opening_cost_gate = CostGate()


PIPELINE_STAGES = [
    "save_pdf",
    "grobid_parse",
    "document_structure",
    "figure_image_extraction",
    "source_chunking",
    "source_embedding",
    # IK-1191: 各チャンクの日本語の要約（検索の鍵）と、その埋め込み。fast・非致命。
    "source_summary_ja",
    "paper_skeleton",
    "rhetorical_role",
    "claim_qualification",
    "equation_semantics",
    "evidence_registry",
    "claim_object_builder",
    "symbol_registry",
    "derivation_chain",
    "figure_table_semantics",
    "apparatus_semantics",
    "thesis_reconstruction",
    "dsl_linking",
    "dsl_embedding",
    "component_assembly",
    "component_graph",
    "narrative_annotator",
    "contextual_explanation",
    "discuss_opening",
    "landscape_placement",
    "course_mapping",
    "blueprint",
    "export_validation",
    "persist_claims_components_graph",
    # 理論モジュール層 Phase 1（theory_module_layer_design.md §13.5）。保存済みグラフを読むので
    # 永続化の**後**、規則 ⑤ が live 行を読むので identity_candidates の**前**。決定論・非LLM・非致命。
    "theory_modules",
    # 概念レジストリ P3-6（concept_registry_design.md §6.2）。永続化の**後**に置く
    # ことで、同一性候補は確定済みの component 行・stable_key を材料にできる。
    # 決定論・非LLM・非致命。
    "identity_candidates",
    # 論文の図解（paper_visual_explainer_design.md §21）。保存済みの主張と今回の解析結果から図の候補を作る。
    # LLM を呼ぶ・非致命・教員が承認した図のある教材では作り直さない。
    "visual_explainer",
    "completed",
]


class PipelineStageError(RuntimeError):
    """pipeline stage 失敗時に raise する。`stage` 属性で停止段階を伝える。"""

    def __init__(self, stage: str, message: str, *, cause: BaseException | None = None):
        super().__init__(f"[{stage}] {message}")
        self.stage = stage
        self.__cause__ = cause


@dataclass
class DocumentPipelineResult:
    document_id: str
    material_id: str
    cartridge_id: str | None
    run_id: str | None
    chunk_count: int = 0
    claim_count: int = 0
    component_count: int = 0
    dsl_node_count: int = 0
    dsl_edge_count: int = 0
    final_stage: str = "completed"
    stage_outputs: dict[str, Any] = field(default_factory=dict)


def _import_agents() -> dict:
    """Lazy import. PYTHONPATH に src/ が入っていることを前提とする。"""
    from episteme_graph.agents.blueprint.agent import BlueprintAgent
    from episteme_graph.agents.claim_object_builder.builder import ClaimObjectBuilder
    from episteme_graph.agents.claim_qualification.agent import ClaimQualificationAgent
    from episteme_graph.agents.component_assembly.agent import ComponentAssemblyAgent
    from episteme_graph.agents.component_graph.agent import ComponentGraphAgent
    from episteme_graph.agents.course_mapping.agent import CourseMappingAgent
    from episteme_graph.agents.derivation_chain.agent import DerivationChainAgent
    from episteme_graph.agents.document_structure.agent import DocumentStructureAgent
    from episteme_graph.agents.dsl_linking.agent import DSLLinkingAgent
    from episteme_graph.agents.equation_semantics.agent import EquationSemanticsAgent
    from episteme_graph.agents.evidence_registry.builder import EvidenceRegistryBuilder
    from episteme_graph.agents.figure_table_semantics.agent import FigureTableSemanticsAgent
    from episteme_graph.agents.paper_skeleton.agent import PaperSkeletonAgent
    from episteme_graph.agents.rhetorical_role.agent import RhetoricalRoleAgent
    from episteme_graph.agents.thesis_reconstruction.agent import ThesisReconstructionAgent

    return {
        "DocumentStructureAgent": DocumentStructureAgent,
        "PaperSkeletonAgent": PaperSkeletonAgent,
        "RhetoricalRoleAgent": RhetoricalRoleAgent,
        "ClaimQualificationAgent": ClaimQualificationAgent,
        "EquationSemanticsAgent": EquationSemanticsAgent,
        "ThesisReconstructionAgent": ThesisReconstructionAgent,
        "DSLLinkingAgent": DSLLinkingAgent,
        "ComponentAssemblyAgent": ComponentAssemblyAgent,
        "ComponentGraphAgent": ComponentGraphAgent,
        "EvidenceRegistryBuilder": EvidenceRegistryBuilder,
        "ClaimObjectBuilder": ClaimObjectBuilder,
        "DerivationChainAgent": DerivationChainAgent,
        "FigureTableSemanticsAgent": FigureTableSemanticsAgent,
        "CourseMappingAgent": CourseMappingAgent,
        "BlueprintAgent": BlueprintAgent,
    }


# ---------------------------------------------------------------------------
# PipelineContext: 全ステージ間で受け渡す状態を1箇所に集約する。
# ---------------------------------------------------------------------------


@dataclass
class PipelineContext:
    """1回の ``run_document_pipeline`` 呼び出しに閉じたステージ間共有状態。

    フィールドは元のインライン実装でローカル変数として持ち回されていた値
    （structure / skeleton / roles / ... 等）と、report_start/report_done/
    save_artifact/artifact/should_use_artifact/finish_target_stage の各クロージャ
    （``run_document_pipeline`` 側で定義されたものをそのまま bind する）で構成する。
    """

    # 固定入力（構築後は不変）
    pdf_bytes: bytes
    document_id: str
    material_id: str
    filename: str | None
    source_kind: str
    cartridge_id: str | None
    course_id: str | None
    run_id: str | None
    agent_classes: dict
    effective_options: dict
    result: DocumentPipelineResult

    # クロージャ（run_document_pipeline が定義したものを構築後に bind する）
    report: Callable | None = None
    report_start: Callable | None = None
    report_item: Callable | None = None
    report_done: Callable | None = None
    save_artifact: Callable | None = None
    artifact: Callable | None = None
    should_use_artifact: Callable | None = None
    finish_target_stage: Callable | None = None
    all_artifacts: Callable | None = None
    # IK-0710: 中断した run のステージ内チェックポイント（``stage_outputs["_stage_checkpoints"]``）。
    # resume（start_stage なし）のときだけ前回 run から引き継ぎ、restart・新規 run では空。
    resume_stage_checkpoints: dict = field(default_factory=dict)

    # ステージ間で受け渡される可変状態
    pdf_path: str | None = None
    tei_xml: str | None = None
    structure: Any = None
    figure_extraction_summary: dict | None = None
    source_chunks: list | None = None
    chunk_index: Any = None
    skeleton: Any = None
    roles: Any = None
    qualified: Any = None
    equations: Any = None
    evidence: Any = None
    claim_objects: Any = None
    symbol_registry: Any = None
    derivations: Any = None
    fig_tbl: Any = None
    apparatus_result: Any = None
    thesis: Any = None
    dsl: Any = None
    component_result: Any = None
    component_graph_result: Any = None
    narrative: Any = None
    course_mapping: Any = None
    blueprint: Any = None
    validation_result_dict: dict | None = None
    skip_graph_persist: bool = False
    skip_component_persist: bool = False
    degraded_stages: list = field(default_factory=list)
    # ノード単位の降格で保存できたときの降格ノード ID（graph_demotion.py）。
    graph_demoted_node_ids: list = field(default_factory=list)


@dataclass
class PipelineStageDef:
    """``_PIPELINE_STEPS`` の1要素。

    ``name`` は PIPELINE_STAGES に対応するステージ名（between-stage の決定論的
    後処理フックには対応する PIPELINE_STAGES エントリが無いため None）。``execute``
    がステージ本体で、``ctx`` を受け取り「target_stage で停止すべきか」(bool) を返す。

    残りのフィールドは「このステージは何を呼ぶのか」の**宣言**で、判定用の集合
    （``LLM_STAGE_NAMES`` / ``LLM_CALLING_STAGE_NAMES`` / ``VISION_STAGE_NAMES``）は
    すべてここから導出する（正本を1箇所にまとめる。提案 §2-9）。既存の呼び出し側が
    位置引数 ``PipelineStageDef(name, execute)`` で生成しているため、すべて
    キーワード既定値付きで後方互換に保つ。

    Attributes:
        llm_kind: このステージが実際に呼ぶものの事実（``LLM_KINDS``）。
            ``text`` = テキスト LLM / ``vision`` = vision LLM / ``embedding`` =
            埋め込みモデル / ``none`` = 決定論的（モデルを呼ばない）。
        model_policy: M層のステージ別モデル選択（``options.models`` の
            ``pipeline:<stage>`` による run override）と使用モデル記録（M7,
            ``stage_outputs["_stage_models"]``）の対象か。**「LLM を呼ぶ事実」とは
            別の意味論**で、``LLM_STAGE_NAMES`` の集合はこのフラグから導出する。
            「LLM-first」と明言されている、または vision/opt-in で実行が二値に決まる
            ステージのみ True にする。``document_structure``（構造優先・曖昧箇所のみ
            LLM 補助）・``figure_table_semantics``（caption-first・LLM enricher 任意）は
            実行時に LLM 呼び出しが実際にあったかどうかを外側（ループ側）から正確に
            判定できないため、記録対象から意図的に除外する（不正確な網羅より正直な
            部分記録を優先する）。``symbol_registry`` / ``derivation_chain`` /
            ``course_mapping`` は非LLM・決定論的なので単純に対象外。
        progress_unit: そのステージ本体が ``report_start(..., unit=...)`` に渡す単位の
            宣言（``PROGRESS_UNITS``。``report_start`` を呼ばないステージは None）。
            静的照合専用で、実行時にはこの値を使わない（呼び出しはリテラルのまま）。
        vision_optional: 主たる呼び出しは ``llm_kind`` のとおりだが、条件付きで vision も
            使うステージの宣言（``equation_semantics`` は再構成が必要な数式のみ切り出し
            画像を添付する。M層では text 扱いのまま = 宣言だけする）。
    """

    name: str | None
    execute: Callable[["PipelineContext"], bool]
    llm_kind: str = LLM_KIND_NONE
    model_policy: bool = False
    progress_unit: str | None = None
    vision_optional: bool = False


def run_document_pipeline(
    *,
    pdf_bytes: bytes,
    document_id: str,
    material_id: str,
    filename: str | None = None,
    source_kind: str = "pdf",
    cartridge_id: str | None = None,
    course_id: str | None = None,
    user_id: str | None = None,
    progress_callback: Callable[[str, dict], None] | None = None,
    agents: dict | None = None,
    resume: bool = True,
    target_stage: str | None = None,
    start_stage: str | None = None,
    options: dict | None = None,
) -> DocumentPipelineResult:
    """新 pipeline 本体。同期実行。

    Args:
        pdf_bytes: 入力バイナリ。source_kind="pdf" では PDF、source_kind="tex_archive"
            では .tar.gz TeX source archive。
        document_id: documents.id。後続で chunks/claims 等の document_id に使う。
        material_id: 教材 ID（chunks.material_id）。
        filename: 元ファイル名（任意・ログ用）。
        cartridge_id: 使用カートリッジ（分野）。解決順は **引数 > env > None**。
            ``None``（未指定）なら ``EPISTEME_DEFAULT_CARTRIDGE_ID`` を見て、それも
            空なら ``None`` のまま = **分野中立の解析**（A層 agent は cartridge_id が
            ``None`` のとき分野語彙・分野検証を読まずに単独動作する）。空文字は
            「教員が明示的に『指定しない』を選んだ」の意味で、env へフォールバック
            **しない**（入口の正直さ: 画面が「指定しない」と言っているのに env の
            分野が黙って効く、を作らない）。
        course_id: 任意。指定された場合のみ component graph を course にも紐づける。
        user_id: 任意。この実行を起こした教員の users.id。U層の帰属（``usage_context``）に
            bind され、M層のモデル解決（``core.llm_policy.resolve_scene_model`` の
            解決順③ = ``scope='user'`` のポリシー行）が参照する。未指定でも従来どおり
            動作する（user 行はスキップされ system 行 → env → tier 既定の順になる）。
        progress_callback: 各 stage 完了時に (stage_name, info_dict) で呼ばれる。
            background_tasks への進捗反映に使う。
        agents: テスト用に注入可能な agent インスタンス dict。
        options: アップロード時オプションのスナップショット（migration 041 §3-2）。
            例: ``{"analyze_images": True}``。``document_analysis_runs.options`` に
            保存され、resume 時は明示指定が無ければ前回 run の options を引き継ぐ。

    Raises:
        PipelineStageError: 任意 stage で復旧不能な失敗が起きた場合。
    """
    if cartridge_id is None:
        # 未指定: env（空なら None = 分野中立）。既定の出荷値は空
        # （.env.example: 「素粒子物理の検証用。他分野・混在コーパスでは空にする」）。
        cartridge_id = (os.getenv("EPISTEME_DEFAULT_CARTRIDGE_ID") or "").strip() or None
    else:
        # 明示指定: 空文字は「指定しない」。env へは戻さない。
        cartridge_id = cartridge_id.strip() or None

    if target_stage is not None and target_stage not in PIPELINE_STAGES:
        raise ValueError(f"unknown pipeline stage: {target_stage}")
    if start_stage is not None and start_stage not in PIPELINE_STAGES:
        raise ValueError(f"unknown pipeline start stage: {start_stage}")
    stage_order = {stage: idx for idx, stage in enumerate(PIPELINE_STAGES)}
    start_index = stage_order[start_stage] if start_stage else None
    if start_stage and target_stage and stage_order[start_stage] > stage_order[target_stage]:
        raise ValueError(f"start_stage {start_stage!r} is after target_stage {target_stage!r}")

    fetched_previous_run = resume and agents is None
    previous_run = (
        get_latest_analysis_run(document_id=document_id, material_id=material_id)
        if fetched_previous_run else None
    )
    # options（migration 041 §3-2）: 明示指定があればそれを優先し、なければ前回 run の
    # options を引き継ぐ（再解析のたびに analyze_images 等を指定しなくても前回の選択が
    # 維持される）。completed 済み run は artifact 再利用の対象から外れる（下の reset）が、
    # options の引き継ぎ元としては有効なので reset **前**にここで確定させる。
    # resume=False の全体再実行（lecture studio の document-pipeline/run 等）でも
    # options だけは最新 run から引き継ぐ — previous_run は artifact 再利用のために
    # resume 時のみ読むが、options の継承はそれとは独立の関心事（agents 注入の
    # ユニットテスト実行では DB を読まない）。
    if options is not None:
        effective_options = dict(options)
    else:
        options_source_run = previous_run
        if not fetched_previous_run and agents is None:
            options_source_run = get_latest_analysis_run(
                document_id=document_id, material_id=material_id
            )
        effective_options = dict((options_source_run or {}).get("options") or {})
    if previous_run and previous_run.get("status") == "completed" and target_stage is None and start_stage is None:
        previous_run = None
    previous_outputs = dict((previous_run or {}).get("stage_outputs") or {})
    previous_artifacts = dict(previous_outputs.get(ARTIFACTS_KEY) or {})
    if start_index is not None:
        previous_artifacts = {
            stage: value
            for stage, value in previous_artifacts.items()
            if stage_order.get(stage, 10_000) < start_index
        }
    # IK-1446: 作り直し（start_stage 指定）の途中で止まった run を再開するとき、作り直しより前に
    # 作られた後段の成果は再利用しない。再利用すると、直した前段と古い後段が 1 つの run に混ざり、
    # 完了と表示される（節の無い論文で、骨格は本文由来・中心の問いは「タイトルからの推定」のまま）。
    stale_after_restart: list[str] = []
    if start_index is None and target_stage is None and previous_run:
        stale_after_restart = stale_stages_after_restart(
            previous_outputs.get(RESTART_KEY),
            get_run_artifact_times((previous_run or {}).get("id")),
            stage_order,
        )
        for stage in stale_after_restart:
            previous_artifacts.pop(stage, None)
    # M7: 前回 run の使用モデル記録を引き継ぐ（resume で artifact 再利用したステージは
    # 前回のモデル記録をそのまま保持し、実際に再実行したステージだけを後段のループが
    # 上書きする。start_index より後ろのステージは今回作り直されるので、artifact と
    # 同じ規則で古い記録を落とす — 捏造しない）。
    stage_models: dict[str, str] = dict(previous_outputs.get(STAGE_MODELS_KEY) or {})
    for stage in stale_after_restart:
        stage_models.pop(stage, None)
    if start_index is not None:
        stage_models = {
            stage: value
            for stage, value in stage_models.items()
            if stage_order.get(stage, 10_000) < start_index
        }
    run_id = (previous_run or {}).get("id")
    if run_id:
        upsert_analysis_run(
            run_id=run_id,
            document_id=document_id,
            material_id=material_id,
            cartridge_id=cartridge_id,
            status="running",
            current_stage=(previous_run or {}).get("current_stage") or "save_pdf",
            stage_outputs={
                "resume": {
                    "resumed": True,
                    **({"stale_stages_recomputed": stale_after_restart} if stale_after_restart else {}),
                },
                # 作り直しの開始点と時刻を run に残す（再開のとき、これより前の後段の成果を見分ける）。
                **(
                    {RESTART_KEY: {
                        "start_stage": start_stage,
                        "started_at": datetime.now(timezone.utc).isoformat(),
                    }}
                    if start_stage and target_stage is None
                    else {}
                ),
                # 作り直しは途中経過を引き継がない。作り直しの途中で止まった run を再開しても
                # 作り直しより前の途中経過を使わないように、ここで外す（IK-1467）。
                **({STAGE_CHECKPOINTS_KEY: {}} if start_stage else {}),
            },
            options=effective_options,
        )
    else:
        run_id = upsert_analysis_run(
            document_id=document_id,
            material_id=material_id,
            cartridge_id=cartridge_id,
            status="running",
            current_stage="save_pdf",
            options=effective_options,
        )

    # U層（LLM 使用量帰属, 設計書 §6）: run_id 確定直後にこのスレッドの帰属文脈を
    # bind する。以降の generate_text 等の呼び出しは report_start() が差し替える
    # "pipeline:{stage}" feature で記録される。
    #
    # user_id も併せて bind する: M層（llm_model_selection_design.md §3）の解決順③
    # （``scope='user'`` のポリシー行）は ``current_usage_context().user_id`` を見るため、
    # ここで bind しないとユーザー別のモデル既定が pipeline 実行では常に無効になる
    # （アップロード UI は run override を常送するため隠れるが、models 未指定の
    # 再解析・API 直呼びでは解決層③に到達しない）。
    bind_usage_context(
        "pipeline",
        user_id=str(user_id) if user_id else None,
        document_id=str(document_id),
        run_id=str(run_id),
        course_id=str(course_id) if course_id else None,
    )

    # restart（start_stage 指定）で artifact が欠けていたため live 実行で補完した
    # earlier stage 名（追加順）。note_backfilled_stage が積む。
    backfilled_stages: list[str] = []

    def report(stage: str, payload: dict | None = None, *, run_status: str = "running") -> None:
        payload = payload or {}
        if progress_callback:
            try:
                progress_callback(stage, payload)
            except Exception:
                logger.warning("progress_callback raised", exc_info=True)
        upsert_analysis_run(
            run_id=run_id,
            document_id=document_id,
            material_id=material_id,
            cartridge_id=cartridge_id,
            status=run_status,
            current_stage=stage,
            stage_outputs={stage: payload},
        )

    def report_start(stage: str, *, total: int | None = None, unit: str | None = None) -> None:
        # U層: ステージ開始イベントでのみ帰属 feature を差し替える（帰属 ID は維持）。
        set_current_feature(f"pipeline:{stage}")
        payload: dict[str, Any] = {"status": "running", "processed": 0}
        if total is not None:
            payload["total"] = total
            payload["progress"] = 0
        if unit:
            payload["unit"] = unit
        report(stage, payload)

    def report_item(stage: str, processed: int, total: int, unit: str | None = None) -> None:
        payload: dict[str, Any] = {
            "status": "running",
            "processed": processed,
            "total": total,
            "progress": int(processed / total * 100) if total else 100,
        }
        if unit:
            payload["unit"] = unit
        report(stage, payload)

    def report_done(stage: str, payload: dict | None = None, *, run_status: str = "running") -> None:
        done_payload = {"status": "completed", "progress": 100}
        done_payload.update(payload or {})
        report(stage, done_payload, run_status=run_status)

    def save_artifact(stage: str, value: Any) -> None:
        # in-memory の全 artifact は resume / should_use_artifact のために保つが、
        # DB へ渡すのは **その1ステージだけ**（artifact は 1 run × 1 stage = 1 行の
        # 生成ログ。knowledge_objects_design.md §6 / KO6。従来は全 artifact を毎回
        # 書き戻しており、run の stage_outputs が単調増加していた = S-9）。
        plain = _to_plain_data(value)
        previous_artifacts[stage] = plain
        upsert_analysis_run(
            run_id=run_id,
            document_id=document_id,
            material_id=material_id,
            cartridge_id=cartridge_id,
            status="running",
            current_stage=stage,
            stage_outputs={ARTIFACTS_KEY: {stage: plain}},
        )

    def artifact(stage: str) -> Any | None:
        return previous_artifacts.get(stage)

    def note_backfilled_stage(stage: str) -> None:
        """restart 時に artifact が欠けていた earlier stage を記録する。

        正直さの原則: 「前回 run に無かったので今回 live 実行で補完した」ことを
        ログと run の ``stage_outputs.resume.backfilled_stages`` に残す（無音で
        埋めない）。``stage_outputs`` は upsert 側で top-level の shallow merge
        （``||``）なので、``resume`` キーは丸ごと置き換わる。既存の
        ``{"resumed": True}`` も併せて書き直すことで情報を落とさない。
        """
        if stage in backfilled_stages:
            return
        backfilled_stages.append(stage)
        logger.warning(
            "restart 対象より前のステージ '%s' の artifact が無いため live 実行で補完する"
            " (document=%s material=%s start_stage=%s)",
            stage, document_id, material_id, start_stage,
        )
        try:
            upsert_analysis_run(
                run_id=run_id,
                document_id=document_id,
                material_id=material_id,
                cartridge_id=cartridge_id,
                status="running",
                current_stage=stage,
                stage_outputs={
                    "resume": {
                        "resumed": True,
                        "backfilled_stages": list(backfilled_stages),
                    }
                },
            )
        except Exception:
            logger.warning(
                "failed to record backfilled stage '%s' on run %s (non-fatal)",
                stage, run_id, exc_info=True,
            )

    def should_use_artifact(stage: str) -> bool:
        has_artifact = artifact(stage) is not None
        if start_index is not None:
            if stage_order[stage] < start_index:
                if not has_artifact:
                    # ステージは後から追加される（例: figure_image_extraction は
                    # 2026-07 追加）ため、それ以前に解析された run には当該
                    # artifact が構造的に存在しない。ここで hard error にすると
                    # 「新ステージが増えるたびに古い run が restart 不能になる」
                    # ので、live 実行へフォールバックする（各ステージ本体は
                    # live 経路を持ち、ctx.pdf_bytes は常に供給される）。
                    # 欠落＝そのステージ追加前の run なので、再利用する後続
                    # artifact が当該ステージ出力を参照していることはなく、
                    # live 補完は additive で整合する。
                    note_backfilled_stage(stage)
                    return False
                return True
            return False
        if target_stage is not None and target_stage != stage and not has_artifact:
            raise PipelineStageError(
                stage,
                f"required artifact '{stage}' is missing for single-stage run '{target_stage}'",
            )
        return target_stage != stage and has_artifact

    def finish_target_stage(stage: str, payload: dict | None = None) -> bool:
        if target_stage != stage:
            return False
        result.final_stage = stage
        # IK-0362: 単一ステージ実行でも、この run の提供元障害の事実を残す。
        target_llm_failures = _completion_llm_failures_outputs(run_id)
        upsert_analysis_run(
            run_id=run_id,
            document_id=document_id,
            material_id=material_id,
            cartridge_id=cartridge_id,
            status="completed",
            current_stage=stage,
            stage_outputs={
                **target_llm_failures,
                # IK-0715: 縮退の事実も完了経路と同じ投影で残す。
                **_completion_degradation_outputs(previous_artifacts, target_llm_failures),
                stage: payload or {"status": "completed", "progress": 100},
            },
        )
        return True

    def all_artifacts() -> dict:
        return dict(previous_artifacts)

    result = DocumentPipelineResult(
        document_id=document_id,
        material_id=material_id,
        cartridge_id=cartridge_id,
        run_id=run_id,
    )

    if agents is None:
        agent_classes = _import_agents()
    else:
        # Tests may override only a subset; fall back to default imports for the rest.
        try:
            default_agents = _import_agents()
        except Exception:
            default_agents = {}
        default_agents.update(agents)
        agent_classes = default_agents

    ctx = PipelineContext(
        pdf_bytes=pdf_bytes,
        document_id=document_id,
        material_id=material_id,
        filename=filename,
        source_kind=source_kind,
        cartridge_id=cartridge_id,
        course_id=course_id,
        run_id=run_id,
        agent_classes=agent_classes,
        effective_options=effective_options,
        result=result,
    )
    ctx.report = report
    ctx.report_start = report_start
    ctx.report_item = report_item
    ctx.report_done = report_done
    ctx.save_artifact = save_artifact
    ctx.artifact = artifact
    ctx.should_use_artifact = should_use_artifact
    ctx.finish_target_stage = finish_target_stage
    ctx.all_artifacts = all_artifacts
    if start_index is None:
        ctx.resume_stage_checkpoints = dict(previous_outputs.get(STAGE_CHECKPOINTS_KEY) or {})

    def _record_stage_model_if_used(
        stage_name: str, had_artifact_before: bool, *, run_finished: bool = False
    ) -> None:
        # M7: 実際に実行した（artifact 再利用ではない）LLM ステージのみ、使用モデルを
        # stage_outputs["_stage_models"] に記録する。resume で artifact を再利用した
        # ステージはここに到達しない前提（had_artifact_before が真）ため、前回の記録が
        # そのまま残る。
        if stage_name not in LLM_STAGE_NAMES or had_artifact_before:
            return
        new_artifact = ctx.artifact(stage_name)
        if new_artifact is None or _stage_artifact_indicates_llm_skip(new_artifact):
            return
        try:
            resolved_model = resolve_scene_model(f"pipeline:{stage_name}").model
        except Exception:
            logger.debug("failed to resolve stage model for %s", stage_name, exc_info=True)
            return
        if not resolved_model:
            return
        stage_models[stage_name] = resolved_model
        upsert_analysis_run(
            run_id=run_id,
            document_id=document_id,
            material_id=material_id,
            cartridge_id=cartridge_id,
            # IK-1447: 単一ステージの実行（start_stage と target_stage が同じ LLM ステージ）では、
            # この記録は finish_target_stage が run を completed にした**後**に来る。ここで running と
            # 書くと、終わった run が解析中のまま残る（次の起動で取り残しとして failed に倒される）。
            status="completed" if run_finished else "running",
            current_stage=stage_name,
            stage_outputs={STAGE_MODELS_KEY: dict(stage_models)},
        )

    try:
        if source_kind not in {"pdf", "tex_archive"}:
            raise ValueError(f"unsupported source_kind: {source_kind}")

        for step in _PIPELINE_STEPS:
            stage_name = step.name
            override_model = _resolve_stage_override_model(stage_name, effective_options)
            had_artifact_before = stage_name is not None and ctx.artifact(stage_name) is not None

            def _run_step(_stage_name=stage_name, _had_artifact_before=had_artifact_before) -> bool:
                stopped_inner = step.execute(ctx)
                if _stage_name is not None:
                    _record_stage_model_if_used(
                        _stage_name, _had_artifact_before, run_finished=bool(stopped_inner)
                    )
                return stopped_inner

            if override_model:
                with model_override(override_model, source=SOURCE_RUN_OVERRIDE):
                    stopped = _run_step()
            else:
                stopped = _run_step()

            if stopped:
                return ctx.result

        _stage_completed(ctx)
        return ctx.result

    except PipelineStageError as exc:
        upsert_analysis_run(
            run_id=run_id,
            document_id=document_id,
            material_id=material_id,
            cartridge_id=cartridge_id,
            status="failed",
            current_stage=exc.stage,
            error_message=str(exc),
        )
        ctx.result.final_stage = exc.stage
        raise
    finally:
        if ctx.pdf_path:
            try:
                os.unlink(ctx.pdf_path)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# ステージ本体（1関数 = 1 stage）。observable な挙動（artifact resume / report_*
# の呼び出し順序・payload / 致命・非致命の分岐）は元のインライン実装と完全一致させる。
# ---------------------------------------------------------------------------


def _stage_save_pdf(ctx: PipelineContext) -> bool:
    # ── Stage 1: save_pdf (一時ファイル化。MinIO への保存は呼び出し側担当) ─
    source_suffix = ".pdf" if ctx.source_kind == "pdf" else ".tar.gz"
    ctx.report_done("save_pdf", {"size_bytes": len(ctx.pdf_bytes), "source_kind": ctx.source_kind})
    with tempfile.NamedTemporaryFile(
        mode="wb", suffix=source_suffix, delete=False
    ) as f:
        f.write(ctx.pdf_bytes)
        ctx.pdf_path = f.name
    return False


def _stage_grobid_parse(ctx: PipelineContext) -> bool:
    # ── Stage 2: grobid_parse ──────────────────────────────────────────
    grobid_artifact = ctx.artifact("grobid_parse")
    fallback_reason: str | None = None
    if ctx.should_use_artifact("grobid_parse"):
        ctx.tei_xml = (grobid_artifact or {}).get("tei_xml") or None
        fallback_reason = (grobid_artifact or {}).get("fallback_reason")
        logger.info("Resuming document pipeline: loaded grobid_parse artifact for document %s", ctx.document_id)
    elif ctx.source_kind == "tex_archive":
        ctx.save_artifact("grobid_parse", {
            "status": "skipped",
            "reason": "tex_archive",
            "tei_bytes": 0,
            "tei_xml": None,
        })
    else:
        ctx.report_start("grobid_parse", total=1, unit="document")
        ctx.tei_xml, fallback_reason, attempts = _grobid_parse_with_retry(ctx.pdf_bytes, ctx.document_id)
        # 文字層で抜けた合字（"de ned" ← defined）を、同じ PDF の文字層を根拠に戻す（IK-1454）。
        # チャンク・構造・主張はすべてこの TEI から作るので、ここで 1 回だけ直す。
        from core.document_pipeline.pdf_ligatures import repair_tei_ligatures
        ctx.tei_xml, ligature_repair = repair_tei_ligatures(ctx.tei_xml, ctx.pdf_bytes)
        ctx.save_artifact("grobid_parse", {
            "status": "ok" if ctx.tei_xml else "fallback",
            "tei_bytes": len(ctx.tei_xml.encode()) if ctx.tei_xml else 0,
            "tei_xml": ctx.tei_xml,
            "ligature_repair": ligature_repair,
            # 落ちた理由を残す（IK-0421: 砂場の 4 論文中 3 本が理由不明の fallback で、題名・式・図の層が
            # 丸ごと PyMuPDF 経路になっていた）。secrets を含まない例外の型と先頭だけ
            "fallback_reason": fallback_reason,
            "attempts": attempts,
        })
    grobid_status = "skipped" if ctx.source_kind == "tex_archive" else ("ok" if ctx.tei_xml else "fallback")
    done_payload: dict[str, Any] = {
        "status": grobid_status,
        "tei_bytes": len(ctx.tei_xml.encode()) if ctx.tei_xml else 0,
    }
    if grobid_status == "fallback":
        done_payload["fallback_reason"] = fallback_reason
    ctx.report_done("grobid_parse", done_payload)
    return ctx.finish_target_stage("grobid_parse", {"status": grobid_status})


def _stage_document_structure(ctx: PipelineContext) -> bool:
    # ── Stage 3: document_structure ────────────────────────────────────
    structure_artifact = ctx.artifact("document_structure")
    if ctx.should_use_artifact("document_structure"):
        ctx.structure = _from_agent_dict("document_structure", structure_artifact)
        logger.info("Resuming document pipeline: loaded document_structure artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("document_structure", total=1, unit="document")
        try:
            if ctx.source_kind == "tex_archive":
                ctx.structure = build_structure_from_tex_archive(
                    ctx.pdf_bytes,
                    document_id=ctx.document_id,
                    source_file=ctx.filename or ctx.pdf_path,
                    cartridge_id=ctx.cartridge_id,
                )
            else:
                ds_agent = ctx.agent_classes["DocumentStructureAgent"]() if isinstance(
                    ctx.agent_classes["DocumentStructureAgent"], type
                ) else ctx.agent_classes["DocumentStructureAgent"]
                ctx.structure = ds_agent.run(
                    pdf_path=ctx.pdf_path,
                    cartridge_id=ctx.cartridge_id,
                    tei_xml=ctx.tei_xml,
                )
            ctx.structure.document_id = ctx.document_id  # 強制的に上書きして後段一貫
        except Exception as exc:
            raise PipelineStageError("document_structure", str(exc), cause=exc) from exc
        ctx.save_artifact("document_structure", ctx.structure)
    ctx.report_done("document_structure", {
        "block_count": len(ctx.structure.blocks),
        "section_count": len(ctx.structure.sections),
    })
    ctx.structure.document_id = ctx.document_id
    if ctx.source_kind == "pdf":
        ctx.structure.source_file = ctx.pdf_path
    return ctx.finish_target_stage("document_structure", {
        "block_count": len(ctx.structure.blocks), "section_count": len(ctx.structure.sections),
    })


def _stage_figure_image_extraction(ctx: PipelineContext) -> bool:
    # ── Stage 2b: figure_image_extraction (non-LLM, deterministic, always runs) ─
    # 画像パイプライン §4: caption ブロックの分類結果 (document_structure) を使う
    # ため直後に置く。チェックボックス (options.analyze_images) に関係なく常時
    # 実行する（決定 0-4-2）。非致命: 失敗しても pipeline は継続する。
    figure_extraction_artifact = ctx.artifact("figure_image_extraction")
    resumed_from_artifact = ctx.should_use_artifact("figure_image_extraction")
    if resumed_from_artifact:
        ctx.figure_extraction_summary = figure_extraction_artifact or {}
        logger.info(
            "Resuming document pipeline: loaded figure_image_extraction artifact for document %s",
            ctx.document_id,
        )
    else:
        ctx.report_start("figure_image_extraction", total=1, unit="builder")
        if ctx.source_kind != "pdf":
            ctx.figure_extraction_summary = {"skipped": True, "reason": "not_pdf"}
        else:
            try:
                from .figure_images import extract_document_figures

                ctx.figure_extraction_summary = extract_document_figures(
                    pdf_bytes=ctx.pdf_bytes,
                    document_id=ctx.document_id,
                    run_id=ctx.run_id,
                    structure=ctx.structure,
                )
            except Exception as exc:
                logger.warning(
                    "figure_image_extraction stage failed (non-fatal): document=%s material=%s error=%s",
                    ctx.document_id, ctx.material_id, exc,
                    exc_info=True,
                )
                ctx.figure_extraction_summary = {"status": "completed", "error": str(exc)}
        ctx.save_artifact("figure_image_extraction", ctx.figure_extraction_summary)
    figure_done_payload = dict(ctx.figure_extraction_summary or {})
    if not resumed_from_artifact and isinstance(figure_done_payload.get("figures"), int):
        # P0-10: 母集合 = 抽出を試みた図（caption 対応 + 残余 embedded）、処理数 =
        # そのうち保存まで通った図。図単位の失敗（`status='failed'` 行）だけが
        # 取りこぼしで、PDF でない / PyMuPDF 不在で抽出自体が走らなかった run は
        # `figures` キーを持たないので報告しない（母集合を推測しない）。
        attempted = int(figure_done_payload.get("figures") or 0)
        failed = int(figure_done_payload.get("failed") or 0)
        _attach_coverage(
            figure_done_payload,
            population=attempted,
            processed=max(attempted - failed, 0),
            reasons=["failed"],
            unit="figures",
        )
    ctx.report_done("figure_image_extraction", figure_done_payload)
    return ctx.finish_target_stage("figure_image_extraction", figure_done_payload)


def _stage_source_chunking(ctx: PipelineContext) -> bool:
    # ── Stage 3: source_chunking ───────────────────────────────────────
    source_chunks_artifact = ctx.artifact("source_chunking")
    if ctx.should_use_artifact("source_chunking"):
        ctx.source_chunks = _from_source_chunks(source_chunks_artifact)
        logger.info("Resuming document pipeline: loaded %d source chunks for document %s", len(ctx.source_chunks), ctx.document_id)
    else:
        ctx.report_start("source_chunking", total=len(ctx.structure.blocks), unit="blocks")
        try:
            ctx.source_chunks = build_source_chunks(ctx.structure)
        except Exception as exc:
            raise PipelineStageError("source_chunking", str(exc), cause=exc) from exc
        ctx.save_artifact("source_chunking", ctx.source_chunks)
    if not ctx.source_chunks:
        raise PipelineStageError(
            "source_chunking",
            "no source chunks produced from document structure",
        )
    ctx.report_done("source_chunking", {"chunk_count": len(ctx.source_chunks)})
    return ctx.finish_target_stage("source_chunking", {"chunk_count": len(ctx.source_chunks)})


def _stage_source_embedding(ctx: PipelineContext) -> bool:
    # ── Stage 4: source_embedding ──────────────────────────────────────
    if ctx.should_use_artifact("source_embedding"):
        ctx.chunk_index = load_source_chunk_index(document_id=ctx.document_id)
        logger.info("Resuming document pipeline: loaded %d persisted chunks for document %s", len(ctx.chunk_index), ctx.document_id)
    else:
        ctx.report_start("source_embedding", total=len(ctx.source_chunks), unit="chunks")
        try:
            ctx.chunk_index = persist_source_chunks(
                document_id=ctx.document_id,
                material_id=ctx.material_id,
                chunks=ctx.source_chunks,
            )
        except Exception as exc:
            raise PipelineStageError("source_embedding", str(exc), cause=exc) from exc
        ctx.save_artifact("source_embedding", {"saved_chunks": len(ctx.chunk_index)})
    ctx.result.chunk_count = len(ctx.chunk_index)
    ctx.report_done("source_embedding", {"saved_chunks": len(ctx.chunk_index), "total": len(ctx.source_chunks), "processed": len(ctx.source_chunks)})
    return ctx.finish_target_stage("source_embedding", {"saved_chunks": len(ctx.chunk_index), "total": len(ctx.source_chunks), "processed": len(ctx.source_chunks)})


def _stage_source_summary_ja(ctx: PipelineContext) -> bool:
    # ── Stage 4b: source_summary_ja（IK-1191）─────────────────────────
    # 各チャンクの日本語の要約（検索の鍵。AI に渡す本文ではない）を fast で作り、埋め込んで
    # chunks.summary_ja / embedding_ja に保存する。要約の無い行だけを対象にする（本文が
    # 変わった行は persist_source_chunks が要約を外す）。失敗は致命にしない。
    if ctx.should_use_artifact("source_summary_ja"):
        logger.info("Resuming document pipeline: chunk summaries already stored for document %s", ctx.document_id)
        payload: dict[str, Any] = dict(ctx.artifact("source_summary_ja") or {})
    else:
        language = chunk_summary_language()
        if not language:
            payload = {"skipped": "disabled", "total": 0, "processed": 0}
        else:
            ctx.report_start("source_summary_ja", total=len(ctx.chunk_index), unit="chunks")
            try:
                stats = summarize_document_chunks(
                    ctx.document_id,
                    progress=lambda done, total: ctx.report_item("source_summary_ja", done, total, "chunks"),
                )
                payload = {**stats.as_dict(), "language": language,
                           "total": stats.targets, "processed": stats.targets}
            except Exception as exc:  # noqa: BLE001 — 要約が無くても本文の埋め込みで引ける
                logger.warning(
                    "source_summary_ja failed for document %s (non-fatal): %s",
                    ctx.document_id, exc, exc_info=True,
                )
                payload = {"failed_stage": True, "error": str(exc)[:200], "total": 0, "processed": 0}
        ctx.save_artifact("source_summary_ja", payload)
    ctx.report_done("source_summary_ja", payload)
    return ctx.finish_target_stage("source_summary_ja", payload)


def _stage_paper_skeleton(ctx: PipelineContext) -> bool:
    # ── Stage 5: paper_skeleton ────────────────────────────────────────
    skeleton_artifact = ctx.artifact("paper_skeleton")
    resumed_from_artifact = ctx.should_use_artifact("paper_skeleton")
    if resumed_from_artifact:
        ctx.skeleton = _from_agent_dict("paper_skeleton", skeleton_artifact)
        logger.info("Resuming document pipeline: loaded paper_skeleton artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("paper_skeleton", total=1, unit="llm_call")
        try:
            ps_agent = _instantiate(ctx.agent_classes["PaperSkeletonAgent"])
            ctx.skeleton = ps_agent.run(
                structure=ctx.structure, cartridge_id=ctx.cartridge_id,
                **_language_run_kwargs(ps_agent, ctx),
            )
        except Exception as exc:
            logger.exception("paper_skeleton stage failed for document=%s material=%s", ctx.document_id, ctx.material_id)
            raise PipelineStageError("paper_skeleton", str(exc), cause=exc) from exc
        ctx.save_artifact("paper_skeleton", ctx.skeleton)
    skeleton_done_payload: dict[str, Any] = {
        "document_id": ctx.document_id, "total": 1, "processed": 1,
    }
    # P0-10: 母集合 = document_structure の level-1 節。骨格判断に見せた節だけが
    # processed で、appendix 除外・上限（既定は上限なし）の取りこぼしを理由コードで残す。
    # resume でも structure artifact から同じ事実が導けるので報告する（source=artifact）。
    skeleton_builder = _input_builder_for(ctx, "PaperSkeletonAgent", "compute_section_coverage")
    if skeleton_builder is not None and getattr(ctx, "structure", None) is not None:
        try:
            facts = skeleton_builder.compute_section_coverage(ctx.structure)
        except Exception:  # pragma: no cover - 防御的
            logger.warning("failed to compute paper_skeleton coverage", exc_info=True)
        else:
            _attach_coverage(
                skeleton_done_payload,
                population=facts["population"],
                processed=facts["processed"],
                reasons=facts["reasons"],
                unit=facts["unit"],
                details=_coverage_details(facts.get("details"), resumed=resumed_from_artifact),
            )
    ctx.report_done("paper_skeleton", skeleton_done_payload)
    return ctx.finish_target_stage("paper_skeleton", skeleton_done_payload)


def _write_stage_checkpoint(ctx: PipelineContext, stage: str, state: dict | None) -> None:
    """ステージ内チェックポイントを run に書く（``state=None`` で当該ステージ分を外す）。

    artifact（1 run × 1 stage の生成ログ = KO6）とは別物で、中断した run を resume した
    ときに完了済みの LLM 呼び出しをやり直さないための作業状態（IK-0710）。書き込み失敗は
    ステージを止めない（チェックポイントが無いだけで、resume は最初からやり直す）。
    """
    checkpoints = dict(ctx.resume_stage_checkpoints or {})
    if state is None:
        # 引き継がなかった（restart の）run 行にも前回の状態が残り得るので、手元に無くても書く。
        checkpoints.pop(stage, None)
    else:
        checkpoints[stage] = state
    ctx.resume_stage_checkpoints = checkpoints
    try:
        upsert_analysis_run(
            run_id=ctx.run_id,
            document_id=ctx.document_id,
            material_id=ctx.material_id,
            cartridge_id=ctx.cartridge_id,
            status="running",
            current_stage=stage,
            stage_outputs={STAGE_CHECKPOINTS_KEY: checkpoints},
        )
    except Exception:  # noqa: BLE001 — チェックポイントはステージを止めない
        logger.warning("failed to write stage checkpoint for %s (non-fatal)", stage, exc_info=True)


def _stage_checkpoint_kwargs(ctx: PipelineContext, stage: str, agent: Any) -> dict[str, Any]:
    """agent.run に渡す ``checkpoint`` / ``checkpoint_callback``（受けない agent には渡さない）。

    前回 run の状態が無いときは、restart で引き継がない run 行に残った古い状態を、
    最初の LLM 呼び出しより前に外す。
    """
    try:
        run_params = inspect.signature(agent.run).parameters
    except (TypeError, ValueError):
        return {}
    if "checkpoint" not in run_params or "checkpoint_callback" not in run_params:
        return {}
    previous = (ctx.resume_stage_checkpoints or {}).get(stage)
    if previous is None:
        _write_stage_checkpoint(ctx, stage, None)
    return {
        "checkpoint": previous,
        "checkpoint_callback": lambda state: _write_stage_checkpoint(ctx, stage, state),
    }


def _stage_rhetorical_role(ctx: PipelineContext) -> bool:
    # ── Stage 6: rhetorical_role ───────────────────────────────────────
    roles_artifact = ctx.artifact("rhetorical_role")
    resumed_from_artifact = ctx.should_use_artifact("rhetorical_role")
    if resumed_from_artifact:
        ctx.roles = _from_agent_dict("rhetorical_role", roles_artifact)
        logger.info("Resuming document pipeline: loaded rhetorical_role artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("rhetorical_role", total=_agent_input_count("rhetorical_role", ctx.agent_classes, ctx.structure, ctx.skeleton, ctx.cartridge_id), unit="blocks")
        try:
            rr_agent = _instantiate(ctx.agent_classes["RhetoricalRoleAgent"])
            # IK-0710: ブロック（窓）ごとの結果をチェックポイントに残し、resume では
            # 未処理のブロックだけを LLM に渡す。
            run_kwargs = _stage_checkpoint_kwargs(ctx, "rhetorical_role", rr_agent)
            ctx.roles = rr_agent.run(
                structure=ctx.structure,
                skeleton=ctx.skeleton,
                cartridge_id=ctx.cartridge_id,
                progress_callback=lambda processed, total: ctx.report_item("rhetorical_role", processed, total, "blocks"),
                **run_kwargs,
            )
        except Exception as exc:
            logger.exception("rhetorical_role stage failed for document=%s material=%s", ctx.document_id, ctx.material_id)
            raise PipelineStageError("rhetorical_role", str(exc), cause=exc) from exc
        ctx.save_artifact("rhetorical_role", ctx.roles)
        # 成果は artifact になった。作業状態のチェックポイントは外す（IK-0710）。
        _write_stage_checkpoint(ctx, "rhetorical_role", None)
    role_done_payload: dict[str, Any] = dict(getattr(ctx.roles, "summary_stats", {}) or {})
    # coverage は agent（input_builder）が summary_stats に載せて来る。resume では
    # それが前回 run の記録であることを印で明示する。
    _restamp_resumed_coverage(role_done_payload, resumed=resumed_from_artifact)
    ctx.report_done("rhetorical_role", role_done_payload)
    return ctx.finish_target_stage("rhetorical_role", role_done_payload)


def _stage_claim_qualification(ctx: PipelineContext) -> bool:
    # ── Stage 7: claim_qualification ───────────────────────────────────
    qualified_artifact = ctx.artifact("claim_qualification")
    resumed_from_artifact = ctx.should_use_artifact("claim_qualification")
    if resumed_from_artifact:
        ctx.qualified = _from_agent_dict("claim_qualification", qualified_artifact)
        logger.info("Resuming document pipeline: loaded claim_qualification artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("claim_qualification", total=_agent_input_count("claim_qualification", ctx.agent_classes, ctx.structure, ctx.skeleton, ctx.cartridge_id, roles=ctx.roles), unit="spans")
        try:
            cq_agent = _instantiate(ctx.agent_classes["ClaimQualificationAgent"])
            ctx.qualified = cq_agent.run(
                structure=ctx.structure, skeleton=ctx.skeleton, roles=ctx.roles,
                cartridge_id=ctx.cartridge_id,
                progress_callback=lambda processed, total: ctx.report_item("claim_qualification", processed, total, "spans"),
                # IK-1467: span ごとの検証済みの結果を残し、再開では入力が同じ span を問い直さない。
                **_stage_checkpoint_kwargs(ctx, "claim_qualification", cq_agent),
            )
        except Exception as exc:
            logger.exception("claim_qualification stage failed for document=%s material=%s", ctx.document_id, ctx.material_id)
            raise PipelineStageError("claim_qualification", str(exc), cause=exc) from exc
        ctx.save_artifact("claim_qualification", ctx.qualified)
        _write_stage_checkpoint(ctx, "claim_qualification", None)
    claim_done_payload: dict[str, Any] = {
        "qualified_count": len(ctx.qualified.qualified_spans),
    }
    # 上限撤廃後の呼び出し回数（agent の自己申告。無い＝旧 run / テストの stub）。
    claim_llm_calls = (getattr(ctx.qualified, "summary_stats", None) or {}).get("llm_calls")
    if isinstance(claim_llm_calls, int) and not isinstance(claim_llm_calls, bool):
        claim_done_payload["llm_calls"] = claim_llm_calls
    # 中断した run の判定済みの結果を使い、LLM を呼ばなかった span の数（IK-1467）。
    resumed_spans = (getattr(ctx.qualified, "summary_stats", None) or {}).get("resumed_spans")
    if resumed_spans:
        claim_done_payload["resumed_spans"] = resumed_spans
    # P0-10: 母集合 = rhetorical_role が出した採否判定対象の span。agent
    # （input_builder）が summary_stats["coverage"] に載せて来るので、それを
    # stage payload へ移す。前回 run の artifact に coverage が無い場合だけ、
    # roles artifact と採否結果の件数から導き直す（source=artifact）。
    claim_coverage = (getattr(ctx.qualified, "summary_stats", None) or {}).get(
        COVERAGE_REPORT_KEY
    )
    if is_coverage_report(claim_coverage):
        _attach_existing_coverage(
            claim_done_payload, claim_coverage, resumed=resumed_from_artifact
        )
    else:
        facts = _claim_qualification_coverage_from_roles(ctx)
        if facts is not None:
            _attach_coverage(
                claim_done_payload,
                population=facts["population"],
                processed=facts["processed"],
                reasons=facts["reasons"],
                unit=facts["unit"],
                details=_coverage_details(
                    facts.get("details"), resumed=resumed_from_artifact
                ),
            )
    ctx.report_done("claim_qualification", claim_done_payload)
    return ctx.finish_target_stage("claim_qualification", claim_done_payload)


def _claim_qualification_coverage_from_roles(ctx: Any) -> dict | None:
    """agent が coverage を出さなかった場合に、roles と採否結果から事実を導く。

    母集合 = rhetorical_role が出した採否判定対象 span、処理数 = accepted /
    rejected / deferred に振り分けられた span。resume ではどちらも前回 run の
    artifact の記録なので、呼び出し側が ``details.source = "artifact"`` を足す。
    導けない（roles が無い）ときは ``None`` を返して報告を足さない（でっち上げない）。
    """
    roles = getattr(ctx, "roles", None)
    annotations = getattr(roles, "role_annotations", None)
    if not annotations:
        return None
    try:
        from episteme_graph.agents.claim_qualification.input_builder import (
            ClaimQualificationInputBuilder,
        )

        population = 0
        for annotation in annotations:
            for span in getattr(annotation, "span_annotations", None) or []:
                if ClaimQualificationInputBuilder._should_include(span, True):
                    population += 1
        qualified = ctx.qualified
        processed = (
            len(getattr(qualified, "qualified_spans", []) or [])
            + len(getattr(qualified, "rejected_spans", []) or [])
            + len(getattr(qualified, "deferred_spans", []) or [])
        )
    except Exception:  # pragma: no cover - 防御的
        logger.warning("failed to derive claim_qualification coverage", exc_info=True)
        return None
    return {
        "population": population,
        "processed": min(processed, population),
        "reasons": ["max_spans"],
        "unit": "spans",
        "details": {},
    }


def _stage_equation_semantics(ctx: PipelineContext) -> bool:
    # ── Stage 8: equation_semantics ────────────────────────────────────
    equations_artifact = ctx.artifact("equation_semantics")
    resumed_from_artifact = ctx.should_use_artifact("equation_semantics")
    resumed_equations = 0
    if resumed_from_artifact:
        ctx.equations = _from_agent_dict("equation_semantics", equations_artifact)
        logger.info("Resuming document pipeline: loaded equation_semantics artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("equation_semantics", total=_agent_input_count("equation_semantics", ctx.agent_classes, ctx.structure, ctx.skeleton, ctx.cartridge_id, roles=ctx.roles), unit="equations")
        try:
            eq_agent = _instantiate(ctx.agent_classes["EquationSemanticsAgent"])
            ctx.equations = eq_agent.run(
                structure=ctx.structure, skeleton=ctx.skeleton, roles=ctx.roles,
                cartridge_id=ctx.cartridge_id,
                progress_callback=lambda processed, total: ctx.report_item("equation_semantics", processed, total, "equations"),
                # IK-1467: 式ごとの検証済みの結果を残し、再開では入力が同じ式を問い直さない。
                **_stage_checkpoint_kwargs(ctx, "equation_semantics", eq_agent),
            )
            resumed_equations = getattr(eq_agent, "resumed_equations", 0)
        except Exception as exc:
            logger.exception("equation_semantics stage failed for document=%s material=%s", ctx.document_id, ctx.material_id)
            raise PipelineStageError("equation_semantics", str(exc), cause=exc) from exc
        ctx.save_artifact("equation_semantics", ctx.equations)
        _write_stage_checkpoint(ctx, "equation_semantics", None)
        try:
            persist_equation_previews_to_chunks(ctx.document_id, ctx.equations)
        except Exception:
            logger.warning(
                "Failed to persist equation previews into chunks for document %s",
                ctx.document_id,
                exc_info=True,
            )
    equation_done_payload: dict[str, Any] = {
        "equations": len(getattr(ctx.equations, "equations", []) or []),
    }
    if isinstance(resumed_equations, int) and resumed_equations:
        equation_done_payload["resumed_equations"] = resumed_equations
    # P0-10: 母集合 = **display の equation_block + inline 数式候補**、処理数 = 実際に
    # 候補化された件数。かつては式ブロックだけを母集合に数えていたため、上限 64 の枠を
    # 式ブロックと inline で分け合った論文（式ブロック 37 + inline 27 = 64）で inline の
    # 切り捨てが `truncated: 0` と報告されていた。母集合・選抜規則の正本は A層の
    # input_builder（`compute_candidate_coverage`）に置き、ここに写経しない。
    # resume でも structure artifact と前回の候補から同じ事実が導ける（source=artifact）。
    equation_builder = _input_builder_for(ctx, "EquationSemanticsAgent", "compute_candidate_coverage")
    if equation_builder is not None and getattr(ctx, "structure", None) is not None:
        try:
            facts = equation_builder.compute_candidate_coverage(ctx.structure)
        except Exception:  # pragma: no cover - 防御的
            logger.warning("failed to compute equation_semantics coverage", exc_info=True)
        else:
            observed = len(getattr(ctx.equations, "equation_candidates", []) or [])
            _attach_coverage(
                equation_done_payload,
                population=facts["population"],
                processed=min(observed, facts["population"]),
                reasons=facts["reasons"],
                unit=facts["unit"],
                details=_coverage_details(facts.get("details"), resumed=resumed_from_artifact),
            )
    ctx.report_done("equation_semantics", equation_done_payload)
    return ctx.finish_target_stage("equation_semantics", equation_done_payload)


def _stage_evidence_registry(ctx: PipelineContext) -> bool:
    # ── Stage 8b: evidence_registry (deterministic, source-backed) ─────
    evidence_artifact = ctx.artifact("evidence_registry")
    if ctx.should_use_artifact("evidence_registry"):
        ctx.evidence = _from_agent_dict("evidence_registry", evidence_artifact)
        logger.info("Resuming document pipeline: loaded evidence_registry artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("evidence_registry", total=1, unit="builder")
        try:
            ctx.evidence = _build_evidence_registry(
                agent_classes=ctx.agent_classes,
                document_id=ctx.document_id,
                cartridge_id=ctx.cartridge_id,
                structure=ctx.structure,
                qualified=ctx.qualified,
                equations=ctx.equations,
                roles=ctx.roles,
            )
        except Exception as exc:
            logger.exception(
                "evidence_registry stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc,
            )
            ctx.evidence = _empty_evidence_registry(ctx.document_id, ctx.cartridge_id)
        ctx.save_artifact("evidence_registry", ctx.evidence)
    ctx.report_done("evidence_registry", {
        "records": len(getattr(ctx.evidence, "records", []) or []),
        "total": 1,
        "processed": 1,
    })
    # Document completeness check at the DocumentStructure / EvidenceRegistry
    # exit (#366): record a deterministic ingest-completeness artifact and
    # propagate failures into document_structure.validation_issues so the
    # signal flows downstream (and a truncated document never silently
    # reaches publish-ready).
    try:
        # equation_semantics (stage 8) runs before this point, so the real
        # EquationRecords are available and MUST be passed so equation artifact
        # coverage reflects them (#420) — otherwise the saved artifact is
        # permanently incomplete for any TeX document with math.
        _record_document_completeness(
            structure=ctx.structure,
            evidence=ctx.evidence,
            equations=ctx.equations,
            document_id=ctx.document_id,
            save_artifact=ctx.save_artifact,
        )
    except Exception:
        logger.exception(
            "document_completeness check failed (non-fatal): document=%s", ctx.document_id
        )
    return ctx.finish_target_stage("evidence_registry", {"records": len(getattr(ctx.evidence, "records", []) or []), "total": 1, "processed": 1})


def _hook_equation_evidence_backfill(ctx: PipelineContext) -> bool:
    """Between evidence_registry and claim_object_builder: resume に関係なく毎回実行。

    ── Stage 8b.1: equation ⇄ evidence back-fill ────────────────────────
    式ブロックの逐語 evidence を式レコードへ決定論的に還流させる
    （``_backfill_equation_evidence_refs`` の docstring が根本原因の記録）。
    非致命: 失敗しても以降のステージはそのまま進む（evidence 未結線の従来動作）。
    """
    try:
        report = _backfill_equation_evidence_refs(
            equations=ctx.equations, evidence=ctx.evidence,
        )
        if report["equations_changed"]:
            ctx.save_artifact("equation_semantics", ctx.equations)
            logger.info(
                "Back-filled equation evidence refs for document %s: equations=%d added=%d",
                ctx.document_id, report["equations_changed"], report["refs_added"],
            )
    except Exception:
        logger.warning(
            "equation evidence back-fill failed (non-fatal): document=%s",
            ctx.document_id, exc_info=True,
        )
    return False


def _stage_claim_object_builder(ctx: PipelineContext) -> bool:
    # ── Stage 8c: claim_object_builder (deterministic claims.json) ─────
    claim_object_artifact = ctx.artifact("claim_object_builder")
    if ctx.should_use_artifact("claim_object_builder"):
        ctx.claim_objects = _from_agent_dict("claim_object_builder", claim_object_artifact)
        logger.info("Resuming document pipeline: loaded claim_object_builder artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("claim_object_builder", total=1, unit="builder")
        # 主張の概念接地 前段（claim_concept_grounding_design.md §5・案 B）:
        # builder は概念を自分で決めず外から渡された辞書で本文を照合する設計なので、
        # レジストリの確定ラベル + カートリッジ別名から辞書を組み、既存の注入口
        # ``concept_resolver`` / ``cartridge_ontology`` へ渡す（DSL はまだ無いので
        # ①（DSL ノード名）は後段フックが足す）。辞書が空なら **None のまま** =
        # 従来動作。A層のコードは触らない（CG1）。
        concept_resolver, cartridge_ontology = _claim_concept_inputs(ctx)
        try:
            ctx.claim_objects = _build_claim_objects(
                agent_classes=ctx.agent_classes,
                document_id=ctx.document_id,
                cartridge_id=ctx.cartridge_id,
                qualified=ctx.qualified,
                equations=ctx.equations,
                evidence=ctx.evidence,
                document_structure=ctx.structure,
                concept_resolver=concept_resolver,
                cartridge_ontology=cartridge_ontology,
            )
        except Exception as exc:
            logger.exception(
                "claim_object_builder stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc,
            )
            ctx.claim_objects = _empty_claim_object_result(ctx.document_id, ctx.cartridge_id)
        ctx.save_artifact("claim_object_builder", ctx.claim_objects)
    ctx.report_done("claim_object_builder", {
        "claims": len(getattr(ctx.claim_objects, "claims", []) or []),
        "total": 1,
        "processed": 1,
    })
    return ctx.finish_target_stage("claim_object_builder", {"claims": len(getattr(ctx.claim_objects, "claims", []) or []), "total": 1, "processed": 1})


def _hook_claim_equation_canonicalization(ctx: PipelineContext) -> bool:
    """Between claim_object_builder and symbol_registry: resume に関係なく毎回実行。

    PIPELINE_STAGES には無い（report_start/finish_target_stage を持たない）決定論的な
    後処理。claim_object_builder の finish_target_stage で停止した場合はここまで到達
    しない（元のインライン実装と同じ条件）。
    """
    # ── Stage 8c.1: claim ID canonicalization contract (issue #340) ────
    # claim_object_builder is the source of truth for claim IDs. Re-map or
    # drop any provisional claim refs still carried by equation_semantics so
    # the downstream derivation_chain / component / graph / export artifacts
    # only ever reference final claim IDs (or nothing). Dropped refs are kept
    # as review warnings — we never silently retain an unresolved ref.
    try:
        eq_dropped = _canonicalize_equation_claim_links(ctx.equations, ctx.claim_objects)
        if eq_dropped:
            ctx.save_artifact("equation_semantics", ctx.equations)
            logger.info(
                "Canonicalized equation claim links for document %s: dropped provisional refs on %d equation(s)",
                ctx.document_id, len(eq_dropped),
            )
    except Exception:
        logger.warning(
            "equation claim-link canonicalization failed (non-fatal): document=%s",
            ctx.document_id, exc_info=True,
        )

    # ── Stage 8c.1b: claim↔equation link symmetry (issue #358) ─────────
    # One-way links are demoted to inferred: moved out of the primary link
    # fields into inferred_equation_ids / inferred_claim_ids (kept, never
    # dropped) plus review metadata on both artifacts.
    try:
        from episteme_graph.agents.id_canonicalization import (
            annotate_claim_equation_link_asymmetries,
        )

        asymmetries = annotate_claim_equation_link_asymmetries(
            ctx.claim_objects, ctx.equations
        )
        if asymmetries:
            ctx.save_artifact("claim_object_builder", ctx.claim_objects)
            ctx.save_artifact("equation_semantics", ctx.equations)
            logger.info(
                "Annotated %d one-way claim↔equation link(s) for document %s",
                asymmetries, ctx.document_id,
            )
    except Exception:
        logger.warning(
            "claim-equation link symmetry annotation failed (non-fatal): document=%s",
            ctx.document_id, exc_info=True,
        )
    return False


def _stage_symbol_registry(ctx: PipelineContext) -> bool:
    # ── Stage 8c.2: symbol_registry (deterministic from equations, #355) ─
    # Aggregates defined/used symbols into a document-wide registry and
    # annotates DefinedSymbol.symbol_id on the equations in place. Non-fatal:
    # downstream stages do not depend on it yet.
    symbol_registry_artifact = ctx.artifact("symbol_registry")
    if ctx.should_use_artifact("symbol_registry"):
        ctx.symbol_registry = _from_agent_dict("symbol_registry", symbol_registry_artifact)
        logger.info("Resuming document pipeline: loaded symbol_registry artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("symbol_registry", total=1, unit="builder")
        ctx.symbol_registry = None
        try:
            from episteme_graph.agents.symbol_registry.builder import SymbolRegistryBuilder

            ctx.symbol_registry = SymbolRegistryBuilder().run(
                ctx.equations, cartridge_id=ctx.cartridge_id
            )
            # Issue #432: derive inter-equation links from structural cues
            # (shared symbols from the registry + textual references), record
            # link_provenance, drop dangling links, and assign link_status.
            # Mutates the equation records in place before they are persisted.
            try:
                from episteme_graph.agents.symbol_registry.link_normalizer import (
                    EquationLinkNormalizer,
                )

                link_summary = EquationLinkNormalizer().normalize(
                    ctx.equations, ctx.symbol_registry
                )
                logger.info(
                    "equation link normalization for document %s: %s links, "
                    "%d dangling dropped, statuses=%s",
                    ctx.document_id,
                    link_summary.get("link_count"),
                    link_summary.get("dangling_dropped", 0),
                    link_summary.get("link_status_counts"),
                )
            except Exception:
                logger.warning(
                    "equation link normalization failed (non-fatal): document=%s",
                    ctx.document_id, exc_info=True,
                )
            # The builder set DefinedSymbol.symbol_id in place and the link
            # normalizer rewrote the equation links; persist the annotated
            # equations so resumes keep the registry references and links.
            ctx.save_artifact("equation_semantics", ctx.equations)
            ctx.save_artifact("symbol_registry", ctx.symbol_registry)
        except Exception as exc:
            logger.warning(
                "symbol_registry stage failed (non-fatal): document=%s error=%s",
                ctx.document_id, exc, exc_info=True,
            )
    symbol_count = len(getattr(ctx.symbol_registry, "records", []) or [])
    ctx.report_done("symbol_registry", {"symbols": symbol_count, "total": 1, "processed": 1})
    return ctx.finish_target_stage("symbol_registry", {"symbols": symbol_count, "total": 1, "processed": 1})


def _stage_derivation_chain(ctx: PipelineContext) -> bool:
    # ── Stage 8d: derivation_chain (deterministic from equation links) ─
    derivation_artifact = ctx.artifact("derivation_chain")
    if ctx.should_use_artifact("derivation_chain"):
        ctx.derivations = _from_agent_dict("derivation_chain", derivation_artifact)
        logger.info("Resuming document pipeline: loaded derivation_chain artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("derivation_chain", total=1, unit="builder")
        try:
            ctx.derivations = _build_derivation_chains(
                agent_classes=ctx.agent_classes,
                cartridge_id=ctx.cartridge_id,
                equations=ctx.equations,
                claim_objects=ctx.claim_objects,
                evidence=ctx.evidence,
            )
        except Exception as exc:
            logger.exception(
                "derivation_chain stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc,
            )
            ctx.derivations = _empty_derivation_chain_result(ctx.document_id, ctx.cartridge_id)
        ctx.save_artifact("derivation_chain", ctx.derivations)
    # Defensive canonicalization (issue #340): even though equations were
    # canonicalized before this stage, re-resolve every derivation step's
    # claim refs against the final claim set so no provisional claim ID can
    # reach component / graph / export from a resumed or stale artifact.
    try:
        deriv_dropped = _canonicalize_derivation_claim_refs(ctx.derivations, ctx.claim_objects)
        if deriv_dropped:
            ctx.save_artifact("derivation_chain", ctx.derivations)
            logger.info(
                "Canonicalized derivation claim refs for document %s: dropped provisional refs on %d step(s)",
                ctx.document_id, len(deriv_dropped),
            )
    except Exception:
        logger.warning(
            "derivation claim-ref canonicalization failed (non-fatal): document=%s",
            ctx.document_id, exc_info=True,
        )
    # Defensive evidence back-fill: the agent copies each step's evidence from the
    # equation record, so a chain built before the equation ⇄ evidence back-fill
    # (Stage 8b.1) — i.e. any resumed derivation_chain artifact — still carries
    # empty ``source_evidence_ids`` and produces graph nodes flagged
    # ``missing_evidence_link``. Deterministic, additive, idempotent, non-fatal.
    try:
        evidence_backfill = _backfill_derivation_evidence_refs(
            derivations=ctx.derivations, equations=ctx.equations,
        )
        if evidence_backfill["steps_changed"]:
            ctx.save_artifact("derivation_chain", ctx.derivations)
            logger.info(
                "Back-filled derivation step evidence refs for document %s: steps=%d added=%d",
                ctx.document_id, evidence_backfill["steps_changed"],
                evidence_backfill["refs_added"],
            )
    except Exception:
        logger.warning(
            "derivation evidence back-fill failed (non-fatal): document=%s",
            ctx.document_id, exc_info=True,
        )
    ctx.report_done("derivation_chain", {
        "chains": len(getattr(ctx.derivations, "chains", []) or []),
        "total": 1,
        "processed": 1,
    })
    return ctx.finish_target_stage("derivation_chain", {"chains": len(getattr(ctx.derivations, "chains", []) or []), "total": 1, "processed": 1})


def _hook_equation_claim_synthesis(ctx: PipelineContext) -> bool:
    """Between derivation_chain and figure_table_semantics: resume に関係なく毎回実行。"""
    # ── Stage 8d.1: equation/derivation claim synthesis (issue #388) ─
    # Turn source-backed equation structure and system-level derivations into
    # atomic equation_backed / derived_from_linked_artifacts claims so the
    # claim artifact is not weak when prose claims miss equation-expressed
    # propositions. Additive and non-fatal: synthesised claims are appended to
    # the claim_object_builder artifact (and to claim_objects so downstream
    # component assembly can cite them).
    synthesis_ok = False
    try:
        synthesized = _synthesize_equation_claims(
            equations=ctx.equations, derivations=ctx.derivations, claim_objects=ctx.claim_objects,
        )
        if synthesized:
            ctx.claim_objects.claims = list(getattr(ctx.claim_objects, "claims", []) or []) + synthesized
            ctx.save_artifact("claim_object_builder", ctx.claim_objects)
            logger.info(
                "Synthesised %d equation/derivation-backed claims for document %s",
                len(synthesized), ctx.document_id,
            )
        synthesis_ok = True
    except Exception:
        logger.warning(
            "equation claim synthesis failed (non-fatal): document=%s",
            ctx.document_id, exc_info=True,
        )

    # ── Stage 8d.2: derivation step ⇄ claim back-fill ────────────────
    # derivation_chain runs *before* the synthesis above, so any claim that only
    # exists as an equation-derived synth claim can never be linked to a step by
    # the agent itself — on a document whose prose claims carry no `equation_ids`
    # that leaves every step with an empty `required_claim_ids` and the
    # theory-operation graph with claim-less nodes. Re-link the already-built
    # chains against the final claim set here (idempotent: a second pass rewrites
    # nothing and saves no artifact). This restores the *claim link*, not strong
    # backing: synth claims are `equation_backed`, so `missing_atomic_claim`
    # stays on the node by design (#306).
    #
    # Gated on `synthesis_ok`: when the synthesis above raised, the claim set is
    # not the final one, so re-linking against it could drop live refs and save a
    # damaged derivation_chain artifact. In that case leave the artifact alone.
    if not synthesis_ok:
        logger.warning(
            "skipping derivation claim back-fill because claim synthesis failed: document=%s",
            ctx.document_id,
        )
        return False
    try:
        backfill = _backfill_derivation_claim_refs(
            derivations=ctx.derivations, claim_objects=ctx.claim_objects,
        )
        if backfill["steps_changed"]:
            ctx.save_artifact("derivation_chain", ctx.derivations)
            logger.info(
                "Back-filled derivation step claim refs for document %s: "
                "steps=%d added=%d dropped=%d",
                ctx.document_id, backfill["steps_changed"],
                backfill["refs_added"], backfill["refs_dropped"],
            )
    except Exception:
        logger.warning(
            "derivation claim back-fill failed (non-fatal): document=%s",
            ctx.document_id, exc_info=True,
        )
    return False


def _stage_figure_table_semantics(ctx: PipelineContext) -> bool:
    # ── Stage 8e: figure_table_semantics (caption-first deterministic) ─
    fig_tbl_artifact = ctx.artifact("figure_table_semantics")
    resumed_from_artifact = ctx.should_use_artifact("figure_table_semantics")
    if resumed_from_artifact:
        ctx.fig_tbl = _from_agent_dict("figure_table_semantics", fig_tbl_artifact)
        logger.info("Resuming document pipeline: loaded figure_table_semantics artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("figure_table_semantics", total=1, unit="builder")
        try:
            ctx.fig_tbl = _build_figure_table_semantics(
                agent_classes=ctx.agent_classes,
                cartridge_id=ctx.cartridge_id,
                structure=ctx.structure,
                evidence=ctx.evidence,
                claim_objects=ctx.claim_objects,
                # span_id -> block_id resolution for the F1 claim cross-link
                # (works both freshly-run and resumed: _stage_claim_qualification
                # restores ctx.qualified from the artifact via from_dict).
                qualified=ctx.qualified,
                language=_run_language(ctx),
            )
        except Exception as exc:
            logger.exception(
                "figure_table_semantics stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc,
            )
            ctx.fig_tbl = _empty_figure_table_result(ctx.document_id, ctx.cartridge_id)
        ctx.save_artifact("figure_table_semantics", ctx.fig_tbl)
    fig_tbl_done_payload: dict[str, Any] = {
        "figures": len(getattr(ctx.fig_tbl, "figures", []) or []),
        "tables": len(getattr(ctx.fig_tbl, "tables", []) or []),
        "total": 1,
        "processed": 1,
    }
    if not resumed_from_artifact:
        # P0-10: caption-first の決定論ステージなので、母集合 = document_structure の
        # figure_caption / table_caption ブロック、処理数 = 生成した figure / table
        # レコード（agent は caption ブロック1つから1レコードを作る）。0/0 は
        # 「caption ブロックが構造化されなかった」ことを上流へ指し示す正直な報告で、
        # 図0件の論文でこの事実が読めるようにする（F-18 の定量サマリ）。
        caption_population = (
            len(_blocks_of_type(ctx.structure, "figure_caption"))
            + len(_blocks_of_type(ctx.structure, "table_caption"))
        )
        _attach_coverage(
            fig_tbl_done_payload,
            population=caption_population,
            processed=(
                fig_tbl_done_payload["figures"] + fig_tbl_done_payload["tables"]
            ),
            reasons=["caption_unresolved"],
            unit="captions",
        )
    ctx.report_done("figure_table_semantics", fig_tbl_done_payload)
    return ctx.finish_target_stage("figure_table_semantics", fig_tbl_done_payload)


def _stage_apparatus_semantics(ctx: PipelineContext) -> bool:
    # ── Stage 8f: apparatus_semantics (vision LLM, opt-in via options.analyze_images) ─
    # 画像パイプライン §5: FigureRecord (figure_table_semantics) と caption 意味付けを
    # 入力に使うためこの位置に置く。出力は component_assembly が下流で消費する (§5-5)。
    apparatus_artifact = ctx.artifact("apparatus_semantics")
    if ctx.should_use_artifact("apparatus_semantics"):
        ctx.apparatus_result = _from_agent_dict("apparatus_semantics", apparatus_artifact)
        if ctx.apparatus_result is None:
            # 前回 run が skipped_by_option / エラーで保存した placeholder。
            # component_assembly には渡さず、そのまま正直に報告する。
            apparatus_done_payload = dict(apparatus_artifact or {})
            apparatus_done_payload.setdefault("status", "completed")
        else:
            apparatus_done_payload = {
                "status": "completed",
                "apparatus_records": len(getattr(ctx.apparatus_result, "apparatus_records", []) or []),
            }
        logger.info(
            "Resuming document pipeline: loaded apparatus_semantics artifact for document %s",
            ctx.document_id,
        )
    else:
        ctx.report_start("apparatus_semantics", total=1, unit="builder")
        if not ctx.effective_options.get("analyze_images"):
            ctx.apparatus_result = None
            apparatus_done_payload = {"status": "completed", "skipped_by_option": True}
            # P0-10: オプション off は「図が無い」ではなく「見ていない」。母集合は
            # figure_image_extraction が保存できた図（試行 - 失敗）から導き、処理数 0 と
            # 理由 `skipped_by_option` を残す。抽出が走らなかった run（`figures` キー
            # 不在）は母集合を推測せず報告しない。
            figure_summary = ctx.figure_extraction_summary or {}
            if isinstance(figure_summary.get("figures"), int):
                extracted = max(
                    int(figure_summary.get("figures") or 0)
                    - int(figure_summary.get("failed") or 0),
                    0,
                )
                _attach_coverage(
                    apparatus_done_payload,
                    population=extracted,
                    processed=0,
                    reasons=["skipped_by_option"],
                    unit="figures",
                )
            ctx.save_artifact("apparatus_semantics", {"skipped_by_option": True})
        else:
            try:
                ctx.apparatus_result, apparatus_done_payload = _build_apparatus_semantics(
                    document_id=ctx.document_id,
                    cartridge_id=ctx.cartridge_id,
                    fig_tbl=ctx.fig_tbl,
                    structure=ctx.structure,
                )
                ctx.save_artifact("apparatus_semantics", ctx.apparatus_result)
            except Exception as exc:
                logger.warning(
                    "apparatus_semantics stage failed (non-fatal): document=%s material=%s error=%s",
                    ctx.document_id, ctx.material_id, exc, exc_info=True,
                )
                ctx.apparatus_result = None
                apparatus_done_payload = {"status": "completed", "error": str(exc)}
                ctx.save_artifact("apparatus_semantics", {"status": "completed", "error": str(exc)})
    ctx.report_done("apparatus_semantics", apparatus_done_payload)
    return ctx.finish_target_stage("apparatus_semantics", apparatus_done_payload)


def _stage_thesis_reconstruction(ctx: PipelineContext) -> bool:
    # ── Stage 9: thesis_reconstruction ─────────────────────────────────
    thesis_artifact = ctx.artifact("thesis_reconstruction")
    resumed_from_artifact = ctx.should_use_artifact("thesis_reconstruction")
    if resumed_from_artifact:
        ctx.thesis = _from_agent_dict("thesis_reconstruction", thesis_artifact)
        logger.info("Resuming document pipeline: loaded thesis_reconstruction artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("thesis_reconstruction", total=1, unit="llm_call")
        try:
            th_agent = _instantiate(ctx.agent_classes["ThesisReconstructionAgent"])
            ctx.thesis = th_agent.run(
                skeleton=ctx.skeleton, qualified_claims=ctx.qualified, equations=ctx.equations,
                cartridge_id=ctx.cartridge_id, claim_objects=ctx.claim_objects,
                **_language_run_kwargs(th_agent, ctx),
            )
        except Exception as exc:
            logger.exception("thesis_reconstruction stage failed for document=%s material=%s", ctx.document_id, ctx.material_id)
            raise PipelineStageError("thesis_reconstruction", str(exc), cause=exc) from exc
        ctx.save_artifact("thesis_reconstruction", ctx.thesis)
    thesis_done_payload: dict[str, Any] = {"total": 1, "processed": 1}
    # P0-10: 上限（claim 32 / equation 16 / logical_block 16）は中心命題の再構成に
    # 必要な文脈サンプリングとして残すが、**どれだけ渡さなかったか**は報告する。
    # 単位が違う 3 種を合算した母集合で、どれが上限に当たったかは理由コードで示す。
    thesis_builder = _input_builder_for(ctx, "ThesisReconstructionAgent", "compute_input_coverage")
    if thesis_builder is not None and getattr(ctx, "qualified", None) is not None:
        try:
            facts = thesis_builder.compute_input_coverage(
                ctx.skeleton,
                ctx.qualified,
                equations=ctx.equations,
                claim_objects=getattr(ctx, "claim_objects", None),
            )
        except Exception:  # pragma: no cover - 防御的
            logger.warning("failed to compute thesis_reconstruction coverage", exc_info=True)
        else:
            _attach_coverage(
                thesis_done_payload,
                population=facts["population"],
                processed=facts["processed"],
                reasons=facts["reasons"],
                unit=facts["unit"],
                details=_coverage_details(facts.get("details"), resumed=resumed_from_artifact),
            )
    ctx.report_done("thesis_reconstruction", thesis_done_payload)
    return ctx.finish_target_stage("thesis_reconstruction", thesis_done_payload)


def _stage_dsl_linking(ctx: PipelineContext) -> bool:
    # ── Stage 10: dsl_linking ──────────────────────────────────────────
    dsl_artifact = ctx.artifact("dsl_linking")
    resumed_from_artifact = ctx.should_use_artifact("dsl_linking")
    if resumed_from_artifact:
        ctx.dsl = _from_agent_dict("dsl_linking", dsl_artifact)
        logger.info("Resuming document pipeline: loaded dsl_linking artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("dsl_linking", total=1, unit="llm_call")
        try:
            dsl_agent = _instantiate(ctx.agent_classes["DSLLinkingAgent"])
            ctx.dsl = dsl_agent.run(
                qualified_claims=ctx.qualified, equations=ctx.equations, thesis=ctx.thesis,
                claim_objects=ctx.claim_objects,
            )
        except Exception as exc:
            logger.exception("dsl_linking stage failed for document=%s material=%s", ctx.document_id, ctx.material_id)
            raise PipelineStageError("dsl_linking", str(exc), cause=exc) from exc
        # Issue #442: cross-link the thesis artifact and the DSL graph so the
        # thesis has explicit traversal anchors and the anchor nodes carry the
        # is_thesis_anchor flag. Deterministic, non-fatal — re-save both.
        try:
            from episteme_graph.agents.thesis_reconstruction.anchor_linker import (
                link_thesis_anchors,
            )
            anchors = link_thesis_anchors(ctx.thesis, ctx.dsl)
            if anchors:
                ctx.save_artifact("thesis_reconstruction", ctx.thesis)
        except Exception as exc:
            logger.warning(
                "thesis anchor linking failed (non-fatal): document=%s error=%s",
                ctx.document_id, exc,
            )
        ctx.save_artifact("dsl_linking", ctx.dsl)
    ctx.result.dsl_node_count = len(ctx.dsl.nodes)
    ctx.result.dsl_edge_count = len(ctx.dsl.edges)
    dsl_done_payload: dict[str, Any] = {
        "nodes": len(ctx.dsl.nodes), "edges": len(ctx.dsl.edges), "total": 1, "processed": 1,
    }
    _attach_claim_input_coverage(
        ctx, dsl_done_payload, "DSLLinkingAgent", resumed=resumed_from_artifact
    )
    ctx.report_done("dsl_linking", dsl_done_payload)
    return ctx.finish_target_stage("dsl_linking", dsl_done_payload)


_CLAIM_CONCEPT_GROUNDING_ARTIFACT = "claim_concept_grounding"


def _hook_claim_concept_grounding(ctx: PipelineContext) -> bool:
    """Between dsl_linking and dsl_embedding: resume に関係なく毎回実行。

    主張の概念接地（``claim_concept_grounding_design.md`` §5・案 B の後段 + 案 A）。
    ``dsl_linking`` の直後に置くのは、DSL ノード名を辞書に足して本文を照合し（①）、
    ``source_refs.claim_ids`` の直接参照からも概念を付ける（①'）ため。決定論・
    LLM 0 回・embedding 0 回（CG2）。``concept_assignment_status`` は触らない（CG3）。

    **生成ログ（artifact）は書き換えない（KO6）**: 接地の結果は専用キー
    ``claim_concept_grounding`` にだけ保存し、``claim_object_builder`` artifact は
    ``claim_object_builder`` ステージが書いたまま残す（「どの agent が何を出したか」の
    記録に後段の加工を混ぜない）。知識行への反映は persist 側が同 artifact を join して
    ``theory_claims.concepts`` に additive マージする（CG §6 = 既存経路）。in-memory の
    ``ctx.claim_objects`` は従来どおり接地済みの値を持つ（本フックは resume でも毎回走る
    ため、新規実行と resume で後段ステージが見る値は一致する）。

    非致命: 失敗しても以降のステージはそのまま進む（概念が増えないだけ）。
    """
    try:
        from core.library import claim_concept_grounding as _grounding
        from core.library import concept_dictionary as _concept_dictionary

        dictionary = _concept_dictionary.build_concept_dictionary(
            cartridge_id=ctx.cartridge_id, dsl=ctx.dsl,
        )
        result = _grounding.ground_claims(ctx.claim_objects, ctx.dsl, dictionary)
        payload = result.to_dict()
        _attach_coverage(
            payload,
            population=result.population,
            processed=result.processed,
            reasons=result.reasons,
            unit="claims",
        )
        ctx.save_artifact(_CLAIM_CONCEPT_GROUNDING_ARTIFACT, payload)
        logger.info(
            "Grounded claim concepts for document %s: claims_changed=%d dictionary=%d",
            ctx.document_id, result.claims_changed, len(dictionary),
        )
    except Exception:
        logger.warning(
            "claim concept grounding failed (non-fatal): document=%s",
            ctx.document_id, exc_info=True,
        )
    return False


def _stage_dsl_embedding(ctx: PipelineContext) -> bool:
    # ── Stage 11: dsl_embedding ────────────────────────────────────────
    ctx.report_start("dsl_embedding", total=1, unit="embedding")
    if not ctx.should_use_artifact("dsl_embedding"):
        try:
            dsl_text = dsl_result_to_search_text(ctx.dsl, document_id=ctx.document_id)
            persist_document_embedding(
                document_id=ctx.document_id,
                material_id=ctx.material_id,
                embedding_type="dsl_graph",
                text=dsl_text,
                metadata={
                    "node_count": len(ctx.dsl.nodes),
                    "edge_count": len(ctx.dsl.edges),
                },
            )
            ctx.save_artifact("dsl_embedding", {"saved": True})
        except Exception as exc:
            # embedding は best-effort（agent pipeline 全体の致命傷にはしない）
            logger.exception("dsl_embedding stage failed (non-fatal): document=%s material=%s error=%s", ctx.document_id, ctx.material_id, exc)
    ctx.report_done("dsl_embedding", {"total": 1, "processed": 1})
    return ctx.finish_target_stage("dsl_embedding", {"total": 1, "processed": 1})


def _stage_component_assembly(ctx: PipelineContext) -> bool:
    # ── Stage 12: component_assembly ───────────────────────────────────
    component_artifact = ctx.artifact("component_assembly")
    reuse_component_artifact = ctx.should_use_artifact("component_assembly")
    if reuse_component_artifact:
        ctx.component_result = _from_agent_dict("component_assembly", component_artifact)
        reuse_component_artifact = _component_assembly_artifact_reusable(
            ctx.component_result, document_id=ctx.document_id, material_id=ctx.material_id,
        )
    if reuse_component_artifact:
        logger.info("Resuming document pipeline: loaded component_assembly artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("component_assembly", total=1, unit="llm_call")
        try:
            ca_agent = _instantiate(ctx.agent_classes["ComponentAssemblyAgent"])
            ca_kwargs: dict[str, Any] = dict(
                qualified_claims=ctx.qualified, equations=ctx.equations,
                thesis=ctx.thesis, dsl=ctx.dsl, cartridge_id=ctx.cartridge_id,
                claim_objects=ctx.claim_objects,
                evidence_registry=ctx.evidence,
                derivations=ctx.derivations,
            )
            # 画像パイプライン §5-5: apparatus_semantics の出力を装置候補として
            # 下流に渡す。別チームが並行して agent 側に同名 kwarg を実装中のため、
            # 未対応なら渡さず素通りさせる（防御的）。
            if ctx.apparatus_result is not None:
                try:
                    run_sig = inspect.signature(ca_agent.run)
                    accepts_apparatus = (
                        "apparatus_semantics" in run_sig.parameters
                        or any(
                            p.kind == inspect.Parameter.VAR_KEYWORD
                            for p in run_sig.parameters.values()
                        )
                    )
                except (TypeError, ValueError):
                    accepts_apparatus = False
                if accepts_apparatus:
                    ca_kwargs["apparatus_semantics"] = ctx.apparatus_result
                else:
                    logger.info(
                        "component_assembly: ComponentAssemblyAgent.run() does not "
                        "accept apparatus_semantics yet; skipping (document=%s)",
                        ctx.document_id,
                    )
            ca_kwargs.update(_language_run_kwargs(ca_agent, ctx))
            ctx.component_result = ca_agent.run(**ca_kwargs)
        except Exception as exc:
            logger.exception("component_assembly stage failed for document=%s material=%s", ctx.document_id, ctx.material_id)
            raise PipelineStageError("component_assembly", str(exc), cause=exc) from exc
        ctx.save_artifact("component_assembly", ctx.component_result)
    ctx.result.component_count = len(ctx.component_result.components)
    component_done_payload: dict[str, Any] = {
        "components": len(ctx.component_result.components), "total": 1, "processed": 1,
    }
    fallback_info = _component_assembly_fallback_info(ctx.component_result)
    if fallback_info:
        logger.warning(
            "component_assembly used deterministic fallback: document=%s material=%s "
            "fallback_reason=%r original_failure_codes=%s fallback_components=%d",
            ctx.document_id, ctx.material_id,
            fallback_info["fallback_reason"],
            fallback_info["original_failure_codes"],
            fallback_info["fallback_component_count"],
        )
        component_done_payload.update(fallback_info)
    _attach_claim_input_coverage(
        ctx, component_done_payload, "ComponentAssemblyAgent", resumed=reuse_component_artifact
    )
    ctx.report_done("component_assembly", component_done_payload)
    return ctx.finish_target_stage("component_assembly", component_done_payload)


def _evidence_text_index(evidence: Any) -> dict[str, str]:
    """``evidence_id -> evidence_text`` (built once per stage, never per claim).

    Records with empty text are skipped so a blank duplicate cannot hide a later
    record that actually carries the quote.
    """
    index: dict[str, str] = {}
    for record in (getattr(evidence, "records", []) or []):
        ev_id = str(getattr(record, "evidence_id", "") or "").strip()
        if not ev_id or ev_id in index:
            continue
        text = str(getattr(record, "evidence_text", "") or "")
        if not text.strip():
            continue
        index[ev_id] = text
    return index


# Only these ``ClaimObjectRecord.support_status`` values may carry evidence text
# into the graph. The normalizer promotes *any* atomic claim with non-empty
# ``evidence_text`` to ``source_backed``, which D層 ledger_builder in turn maps to
# a learner-facing verification label — so a claim whose evidence link was judged
# weak (``partially_source_backed``) or broken (``review_required``), or that is
# not source-text backed at all (``derived`` / ``inferred`` / ``external`` /
# ``unknown``), must not be able to reach that tier. A層 gates its own confirmed
# tier on the same single status (``ClaimObjectBuilder._concept_assignment_status``).
_STRONG_BACKING_SUPPORT_STATUSES = frozenset({"source_backed"})


def _claim_may_back_strongly(claim: Any) -> bool:
    """Whether this claim is allowed to supply ``evidence_text`` (strong backing)."""
    from episteme_graph.agents.claim_object_builder.schema import normalize_atomicity

    # A missing/blank support_status means the legacy artifact predates the field;
    # ClaimObjectRecord's own default is source_backed, so keep that reading.
    # Every other value has to be on the allowlist (fail-closed on unknown vocabulary).
    status = str(getattr(claim, "support_status", "") or "").strip().lower() or "source_backed"
    if status not in _STRONG_BACKING_SUPPORT_STATUSES:
        return False
    # Defence against legacy artifacts whose is_atomic contradicts atomicity
    # (e.g. is_atomic=True alongside "non_atomic"): the stricter signal wins.
    raw_atomicity = str(getattr(claim, "atomicity", "") or "").strip()
    if raw_atomicity and normalize_atomicity(raw_atomicity) != "atomic":
        return False
    return True


def _component_graph_claims(ctx: PipelineContext) -> list[dict[str, Any]]:
    """Flatten claims for ComponentGraphAgent (Material 4 + atomic-claim backing).

    ``ComponentGraphAgent._build_claim_index`` reads ``text`` / ``evidence_text`` /
    ``is_atomic`` and the normalizer's ``_atomic_claim_ids`` only counts a claim as
    strong (atomic) backing when ``is_atomic`` is not False **and** ``evidence_text``
    is non-empty (issue #306 / #317). ``ClaimObjectRecord`` stores the evidence by
    reference (``source_evidence_ids``), so the registry text has to be resolved here
    — otherwise every node ends up with ``missing_atomic_claim`` and no node can ever
    reach ``source_backed``.

    Evidence text is only supplied for claims that may become strong backing
    (see ``_claim_may_back_strongly``); every other claim is still forwarded with
    its id / text / ``is_atomic`` but keeps an empty ``evidence_text``, so the node
    stays on the cautious side with ``missing_atomic_claim``. Unresolvable evidence
    likewise stays empty (no placeholder text).
    """
    evidence_texts = _evidence_text_index(getattr(ctx, "evidence", None))
    flat_claims: list[dict[str, Any]] = []
    eligible = 0
    resolved = 0
    for claim in (getattr(ctx.claim_objects, "claims", []) or []):
        evidence_ids = [
            ev_id for ev_id in
            (str(raw or "").strip() for raw in (getattr(claim, "source_evidence_ids", []) or []))
            if ev_id
        ]
        evidence_text = ""
        if evidence_ids and _claim_may_back_strongly(claim):
            eligible += 1
            for ev_id in evidence_ids:
                text = evidence_texts.get(ev_id, "")
                if text.strip():
                    evidence_text = text
                    resolved += 1
                    break
        entry: dict[str, Any] = {
            "claim_id": getattr(claim, "claim_id", ""),
            "text": getattr(claim, "text", "") or "",
            "evidence_text": evidence_text,
        }
        # ClaimObjectRecord has no `claim_level`; only the fields it really owns
        # are forwarded (do not invent metadata the record does not carry).
        # `atomicity` is not forwarded either — `_build_claim_index` never reads it.
        is_atomic = getattr(claim, "is_atomic", None)
        if is_atomic is not None:
            entry["is_atomic"] = is_atomic
        flat_claims.append(entry)
    if eligible and not resolved:
        logger.warning(
            "component_graph claim enrichment resolved no evidence text: "
            "document=%s material=%s claims=%d eligible=%d evidence_records=%d",
            getattr(ctx, "document_id", None), getattr(ctx, "material_id", None),
            len(flat_claims), eligible, len(evidence_texts),
        )
    return flat_claims


def _stage_component_graph(ctx: PipelineContext) -> bool:
    # ── Stage 12a: component_graph (hybrid deterministic/LLM edge builder) ─
    component_graph_artifact = ctx.artifact("component_graph")
    if ctx.should_use_artifact("component_graph"):
        ctx.component_graph_result = _from_agent_dict("component_graph", component_graph_artifact)
        logger.info("Resuming document pipeline: loaded component_graph artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("component_graph", total=1, unit="llm_call")
        try:
            cg_agent = _instantiate(ctx.agent_classes["ComponentGraphAgent"])
            # Flatten claims for Material 4 context + atomic-claim backing
            flat_claims = _component_graph_claims(ctx)
            # Flatten evidence records for Material 4 context
            flat_evidence = [
                {"evidence_id": r.evidence_id, "evidence_text": r.evidence_text}
                for r in (getattr(ctx.evidence, "records", []) or [])
            ]
            ctx.component_graph_result = cg_agent.run(
                components=ctx.component_result,
                dsl=ctx.dsl,
                derivations=ctx.derivations,
                claims=flat_claims,
                evidence_snippets=flat_evidence,
                cartridge_id=ctx.cartridge_id,
            )
        except Exception as exc:
            logger.exception(
                "component_graph stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc,
            )
            # フォールバック: ノードのみ、エッジなし
            from episteme_graph.agents.component_graph.schema import ComponentGraphResult
            ctx.component_graph_result = ComponentGraphResult.make_fallback(
                ctx.document_id, ctx.cartridge_id, str(exc)
            )
        ctx.save_artifact("component_graph", ctx.component_graph_result)
    # Issue #449: propagate the thesis-anchor flag onto the component graph so
    # the UI can always highlight the argument's goal nodes. Deterministic and
    # non-fatal; applied on both fresh and resumed graphs (mutates in place,
    # so the DB persist below carries the flag).
    try:
        from episteme_graph.agents.component_graph.anchor_linker import (
            link_component_thesis_anchors,
        )
        link_component_thesis_anchors(ctx.thesis, ctx.component_graph_result)
    except Exception as exc:
        logger.warning(
            "component thesis-anchor linking failed (non-fatal): document=%s error=%s",
            ctx.document_id, exc,
        )
    # Issue #451: propagate DSL edge polarity onto the component graph so the UI
    # can visualise promotion vs. inhibition. Deterministic, non-fatal.
    try:
        from episteme_graph.agents.component_graph.edge_polarity_linker import (
            link_component_edge_polarity,
        )
        link_component_edge_polarity(ctx.dsl, ctx.component_graph_result)
    except Exception as exc:
        logger.warning(
            "component edge polarity linking failed (non-fatal): document=%s error=%s",
            ctx.document_id, exc,
        )
    ctx.report_done("component_graph", {
        "nodes": len(getattr(ctx.component_graph_result, "nodes", []) or []),
        "edges": len(getattr(ctx.component_graph_result, "edges", []) or []),
        "total": 1,
        "processed": 1,
    })
    return ctx.finish_target_stage("component_graph", {"nodes": len(getattr(ctx.component_graph_result, "nodes", []) or []), "edges": len(getattr(ctx.component_graph_result, "edges", []) or []), "total": 1, "processed": 1})


def _stage_narrative_annotator(ctx: PipelineContext) -> bool:
    # ── Stage 12a.1: narrative_annotator (reading layer for main graph, #360) ─
    # Annotation-only LLM stage: graph_summary / narrative_role /
    # transition_text are stored as a separate artifact and never modify the
    # graph. Non-fatal: downstream stages do not depend on it.
    narrative_artifact = ctx.artifact("narrative_annotator")
    if ctx.should_use_artifact("narrative_annotator"):
        ctx.narrative = _from_agent_dict("narrative_annotator", narrative_artifact)
        logger.info("Resuming document pipeline: loaded narrative_annotator artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("narrative_annotator", total=1, unit="llm_call")
        ctx.narrative = None
        try:
            from episteme_graph.agents.narrative_annotator.agent import NarrativeAnnotator

            narrative_agent = NarrativeAnnotator()
            ctx.narrative = narrative_agent.run(
                ctx.component_graph_result,
                thesis=ctx.thesis,
                derivations=ctx.derivations,
                cartridge_id=ctx.cartridge_id,
                equations=ctx.equations,
                claim_objects=ctx.claim_objects,
                **_language_run_kwargs(narrative_agent, ctx),
            )
            ctx.save_artifact("narrative_annotator", ctx.narrative)
        except Exception as exc:
            logger.warning(
                "narrative_annotator stage failed (non-fatal): document=%s error=%s",
                ctx.document_id, exc, exc_info=True,
            )
    narrative_counts = {
        "node_narratives": len(getattr(ctx.narrative, "node_narratives", []) or []),
        "edge_narratives": len(getattr(ctx.narrative, "edge_narratives", []) or []),
        "total": 1,
        "processed": 1,
    }
    ctx.report_done("narrative_annotator", narrative_counts)
    return ctx.finish_target_stage("narrative_annotator", narrative_counts)


def _stage_contextual_explanation(ctx: PipelineContext) -> bool:
    # ── Stage 12a.2: contextual_explanation (Track A, hierarchical_context_
    # explanation_design.md §5.1). Placed after component_graph /
    # narrative_annotator and before course_mapping: at this point thesis /
    # derivation / symbol_registry / figure iterative_analysis have all
    # already run (E7), and equation_semantics (stage 8, much earlier) finally
    # gets a position-in-the-paper it never had before (gap (a)). Non-fatal:
    # failures here never block course_mapping / persistence.
    ctxexpl_artifact = ctx.artifact("contextual_explanation")
    if ctx.should_use_artifact("contextual_explanation"):
        ctxexpl_payload = dict(ctxexpl_artifact or {})
        logger.info(
            "Resuming document pipeline: loaded contextual_explanation artifact for document %s",
            ctx.document_id,
        )
    else:
        ctx.report_start("contextual_explanation", total=1, unit="builder")
        try:
            ctxexpl_payload = _build_contextual_explanation(
                document_id=ctx.document_id,
                cartridge_id=ctx.cartridge_id,
                component_result=ctx.component_result,
                claim_objects=ctx.claim_objects,
                equations=ctx.equations,
                fig_tbl=ctx.fig_tbl,
                apparatus_result=ctx.apparatus_result,
                thesis=ctx.thesis,
                # 指示書 §5.2 の required equation 導出に使う（material_id =
                # 既存コース snapshot の逆引きキー、derivations = 導出結果の式）。
                material_id=ctx.material_id,
                derivations=ctx.derivations,
                effective_options=ctx.effective_options,
            )
        except Exception as exc:
            logger.warning(
                "contextual_explanation stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc, exc_info=True,
            )
            ctxexpl_payload = {"status": "completed", "error": str(exc)}
        ctx.save_artifact("contextual_explanation", ctxexpl_payload)
    ctx.report_done("contextual_explanation", dict(ctxexpl_payload))
    return ctx.finish_target_stage("contextual_explanation", dict(ctxexpl_payload))


def _stage_discuss_opening(ctx: PipelineContext) -> bool:
    # ── Stage 12a.3: discuss_opening (discuss_opening_authoring_design.md §4.1).
    # Registered after contextual_explanation and before course_mapping: thesis /
    # graph / derivation / narrative / figure analysis have all run by now, so the
    # only generated ingredient the opening screen lacks (「議論のきっかけ」) can be
    # grounded in D層の未検証前提 + derivation の operation 列 + thesis の合成文.
    # Non-fatal: a failure here never blocks course_mapping / persistence.
    discuss_artifact = ctx.artifact("discuss_opening")
    if ctx.should_use_artifact("discuss_opening"):
        discuss_payload = dict(discuss_artifact or {})
        logger.info(
            "Resuming document pipeline: loaded discuss_opening artifact for document %s",
            ctx.document_id,
        )
    else:
        ctx.report_start("discuss_opening", total=1, unit="builder")
        try:
            discuss_payload = _build_discuss_opening(
                document_id=ctx.document_id,
                cartridge_id=ctx.cartridge_id,
                artifacts=ctx.all_artifacts(),
                derivations=ctx.derivations,
                equations=ctx.equations,
                # 解析 run の生成言語（options.language）。env より優先する。
                language=_run_generation_language(ctx.effective_options),
            )
        except Exception as exc:
            logger.warning(
                "discuss_opening stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc, exc_info=True,
            )
            discuss_payload = {"status": "completed", "error": str(exc)}
        ctx.save_artifact("discuss_opening", discuss_payload)
    ctx.report_done("discuss_opening", dict(discuss_payload))
    return ctx.finish_target_stage("discuss_opening", dict(discuss_payload))


def _stage_landscape_placement(ctx: PipelineContext) -> bool:
    # ── Stage 12a.4: landscape_placement (knowledge_landscape_design.md §7.1).
    # Registered after discuss_opening and before course_mapping: thesis /
    # claim_object_builder / paper_skeleton have all run by now, so the paper can be
    # placed onto the frozen reference maps (atlas_skeletons) with resolved text as
    # the only material. Non-fatal: a failure here never blocks course_mapping /
    # persistence, and placements are always written as `inferred` (LS3 — a teacher
    # confirms them later).
    landscape_artifact = ctx.artifact("landscape_placement")
    if ctx.should_use_artifact("landscape_placement"):
        landscape_payload = dict(landscape_artifact or {})
        logger.info(
            "Resuming document pipeline: loaded landscape_placement artifact for document %s",
            ctx.document_id,
        )
    else:
        ctx.report_start("landscape_placement", total=1, unit="builder")
        try:
            landscape_payload = _build_landscape_placement(ctx)
        except Exception as exc:
            logger.warning(
                "landscape_placement stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc, exc_info=True,
            )
            landscape_payload = {"status": "completed", "error": str(exc)}
        ctx.save_artifact("landscape_placement", landscape_payload)
    ctx.report_done("landscape_placement", dict(landscape_payload))
    return ctx.finish_target_stage("landscape_placement", dict(landscape_payload))


def _stage_course_mapping(ctx: PipelineContext) -> bool:
    # ── Stage 12b: course_mapping (deterministic component → topic map) ─
    course_mapping_artifact = ctx.artifact("course_mapping")
    if ctx.should_use_artifact("course_mapping"):
        ctx.course_mapping = _from_agent_dict("course_mapping", course_mapping_artifact)
        logger.info("Resuming document pipeline: loaded course_mapping artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("course_mapping", total=1, unit="builder")
        try:
            ctx.course_mapping = _build_course_mapping(
                agent_classes=ctx.agent_classes,
                document_id=ctx.document_id,
                cartridge_id=ctx.cartridge_id,
                component_result=ctx.component_result,
                claim_objects=ctx.claim_objects,
            )
        except Exception as exc:
            logger.exception(
                "course_mapping stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc,
            )
            ctx.course_mapping = _empty_course_mapping_result(ctx.document_id, ctx.cartridge_id)
        ctx.save_artifact("course_mapping", ctx.course_mapping)
    ctx.report_done("course_mapping", {
        "topics": len(getattr(ctx.course_mapping, "topics", []) or []),
        "total": 1,
        "processed": 1,
    })
    return ctx.finish_target_stage("course_mapping", {"topics": len(getattr(ctx.course_mapping, "topics", []) or []), "total": 1, "processed": 1})


def _stage_blueprint(ctx: PipelineContext) -> bool:
    # ── Stage 12c: blueprint (narrative arc) ───────────────────────────
    blueprint_artifact_data = ctx.artifact("blueprint")
    if ctx.should_use_artifact("blueprint"):
        ctx.blueprint = _from_agent_dict("blueprint", blueprint_artifact_data)
        logger.info("Resuming document pipeline: loaded blueprint artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("blueprint", total=1, unit="builder")
        try:
            ctx.blueprint = _build_blueprint(
                agent_classes=ctx.agent_classes,
                course_mapping=ctx.course_mapping,
                component_result=ctx.component_result,
                course_id=ctx.course_id,
            )
        except Exception as exc:
            logger.exception(
                "blueprint stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc,
            )
            ctx.blueprint = _empty_blueprint_result(ctx.document_id, ctx.course_id)
        ctx.save_artifact("blueprint", ctx.blueprint)
    ctx.report_done("blueprint", {
        "steps": len(getattr(ctx.blueprint, "narrative_arc", []) or []),
        "total": 1,
        "processed": 1,
    })
    return ctx.finish_target_stage("blueprint", {"steps": len(getattr(ctx.blueprint, "narrative_arc", []) or []), "total": 1, "processed": 1})


def _stage_export_validation(ctx: PipelineContext) -> bool:
    # ── Stage 12d: export_validation ───────────────────────────────────
    export_validation_artifact = ctx.artifact("export_validation")
    if ctx.should_use_artifact("export_validation"):
        ctx.validation_result_dict = export_validation_artifact
        logger.info("Resuming document pipeline: loaded export_validation artifact for document %s", ctx.document_id)
    else:
        ctx.report_start("export_validation", total=1, unit="gate")
        try:
            from .export_validation_gate import ExportValidationGate

            gate = ExportValidationGate()
            validation_result = gate.run(
                artifacts=ctx.all_artifacts(),
                component_result=ctx.component_result,
                course_mapping=ctx.course_mapping,
                claim_objects=ctx.claim_objects,
                evidence=ctx.evidence,
                dsl=ctx.dsl,
            )
            ctx.validation_result_dict = validation_result.to_dict()
        except Exception as exc:
            logger.exception(
                "export_validation stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc,
            )
            ctx.validation_result_dict = {
                "status": "passed_with_warnings",
                "exportable": True,
                "publish_ready": False,
                "errors": [],
                "warnings": [{"code": "GATE_ERROR", "message": str(exc), "artifact": "export_validation"}],
                "review_items": [],
                "summary": {"error_count": 0, "warning_count": 1, "review_required_count": 0},
            }
        ctx.save_artifact("export_validation", ctx.validation_result_dict)
    # Keep the gate verdict under `gate_status` (passed / passed_with_warnings
    # / needs_review / failed_validation) and let report_done/finish_target_stage
    # set `status="completed"`, so the UI stage mark reflects "this stage ran"
    # rather than mis-mapping the verdict string to a blank "not_started" dot.
    export_validation_payload = {
        "gate_status": ctx.validation_result_dict.get("status"),
        "error_count": (ctx.validation_result_dict.get("summary") or {}).get("error_count", 0),
        "warning_count": (ctx.validation_result_dict.get("summary") or {}).get("warning_count", 0),
        "total": 1,
        "processed": 1,
    }
    ctx.report_done("export_validation", export_validation_payload)
    return ctx.finish_target_stage("export_validation", {"status": "completed", **export_validation_payload})


# Export-validation failure: graceful degradation ─────────────────
# 設計原則: source_embedding が成功した後は status=failed にしない。
# chunks + embeddings は常に保存済みであり RAG は必ず動く。
# validation エラーは「どの機能が使えないか」を示すだけで、
# ユーザーを完全に詰まらせてはならない。
#
# エラーの種類に応じて persist をスキップし、completed（機能縮退）で完了する:
#   component_graph エラー   → ノード単位で解消できる error だけなら、該当ノードを
#                              debug / review_required に降格して再検証し、error が
#                              ゼロならグラフを保存する（graph_demotion.py・P4）。
#                              それ以外は graph のみスキップ、claims + components は保存
#   no_components /
#   deterministic_fallback   → components + graph スキップ、claims は保存
#   その他の品質エラー       → すべて保存（review_required フラグのみ）
#
# status=failed になる唯一のケースは source_chunking / source_embedding の
# 失敗（= chunks が保存されていない）であり、それは既にパイプライン前段で
# PipelineStageError として raise 済み。
_COMPONENT_SKIP_CODES = {
    # LLM が完全に失敗して placeholder しかない → コンポーネント保存不可
    "component_assembly_deterministic_fallback",
    # コンポーネントが 1 件もない → 保存対象なし
    "no_components",
    # コンポーネント型が不正 → DB スキーマ違反になる
    "invalid_component_type",
}


def _compute_persist_degradation_flags(ctx: PipelineContext) -> None:
    """export_validation の結果から persist スキップフラグを計算する（#3ステージ間の非常時後処理）。

    元の実装では export_validation の finish_target_stage チェック直後・
    persist_claims_components_graph の report_start より前に無条件（resume 有無に
    関係なく）実行されていた。ここではその到達条件を維持するため
    ``_stage_persist_claims_components_graph`` の先頭で呼ぶ。
    """
    ctx.skip_graph_persist = False
    ctx.skip_component_persist = False
    ctx.degraded_stages = []
    ctx.graph_demoted_node_ids = []
    if ctx.validation_result_dict.get("status") == "failed_validation":
        all_val_errors = ctx.validation_result_dict.get("errors") or []
        component_skip_errors = [e for e in all_val_errors if e.get("code") in _COMPONENT_SKIP_CODES]
        graph_errors = [e for e in all_val_errors if e.get("artifact") == "component_graph"]

        if component_skip_errors:
            # components も graph も保存しない: claims だけ保存して completed
            ctx.skip_component_persist = True
            ctx.skip_graph_persist = True
            ctx.degraded_stages = ["component_assembly", "component_graph"]
            logger.warning(
                "ExportValidationGate: コンポーネント生成不可 (%d error(s)) — "
                "claims のみ保存して completed に移行: document=%s material=%s",
                len(all_val_errors), ctx.document_id, ctx.material_id,
            )
        elif graph_errors and _try_node_demotion(ctx, graph_errors):
            # ノード単位の降格で再検証を通った: グラフを保存する（降格ノードは debug 層）。
            logger.warning(
                "ExportValidationGate: component_graph エラー (%d) — %d ノードを debug に"
                "降格して graph を保存: document=%s material=%s",
                len(graph_errors), len(ctx.graph_demoted_node_ids),
                ctx.document_id, ctx.material_id,
            )
        elif graph_errors:
            # graph のみスキップ、claims + components は保存
            ctx.skip_graph_persist = True
            ctx.degraded_stages = ["component_graph"]
            logger.warning(
                "ExportValidationGate: component_graph エラー (%d) — "
                "graph のみスキップして completed に移行: document=%s material=%s",
                len(graph_errors), ctx.document_id, ctx.material_id,
            )
        else:
            # その他の品質エラー: 全部保存して review_required フラグを残す
            ctx.degraded_stages = []
            logger.warning(
                "ExportValidationGate: 品質エラー (%d) — "
                "全アーティファクトを保存して completed に移行: document=%s material=%s",
                len(all_val_errors), ctx.document_id, ctx.material_id,
            )


def _try_node_demotion(ctx: PipelineContext, graph_errors: list) -> bool:
    """component_graph の hard error をノード単位の降格で解消できれば True。

    降格版は ``ctx.component_graph_result`` に差し替える（component_graph の artifact は
    書き換えない = KO6。降格は persist の時点で毎回決定論的に再計算される）。
    """
    from .graph_demotion import try_demote_graph

    try:
        demoted, node_ids = try_demote_graph(ctx.component_graph_result, graph_errors)
    except Exception:  # noqa: BLE001 - 降格に失敗したら従来どおりスキップ
        logger.exception("component_graph node demotion failed: document=%s", ctx.document_id)
        return False
    if demoted is None:
        return False
    ctx.component_graph_result = demoted
    ctx.graph_demoted_node_ids = list(node_ids)
    return True


def _stage_persist_claims_components_graph(ctx: PipelineContext) -> bool:
    _compute_persist_degradation_flags(ctx)
    # ── Stage 13: persist_claims_components_graph ──────────────────────
    ctx.report_start("persist_claims_components_graph", total=3, unit="tables")
    if ctx.should_use_artifact("persist_claims_components_graph"):
        persisted = ctx.artifact("persist_claims_components_graph") or {}
        ctx.result.claim_count = int(persisted.get("claims") or 0)
    else:
        try:
            saved_claims = persist_qualified_claims(
                document_id=ctx.document_id,
                qualified_result=ctx.qualified,
                chunk_index=ctx.chunk_index,
                thesis_result=ctx.thesis,
                # legacy_ids の一意化（知識構造の見直し 2026-09-12 P0-6 / S-3 / F-4）:
                # claim object の ID を span 行に載せるため、対応付けに必要な
                # claim_object_builder と evidence_registry の成果を渡す。
                claim_objects=ctx.claim_objects,
                evidence_registry=ctx.evidence,
                # equation.equation_stable_keys の材料（純計算・DB を読まない）。
                equations=ctx.equations,
                # 主張の概念接地（CG §6）: 概念ごとの出所（source / entry_id /
                # mapping_justification / canonical）を concepts の各要素へ additive に
                # マージする材料。フックが走っていなければ None = 従来どおり。
                concept_grounding=ctx.artifact(_CLAIM_CONCEPT_GROUNDING_ARTIFACT),
                run_id=ctx.run_id,
            )
            claim_id_map: dict[str, str] = {}
            for saved in saved_claims:
                # 突合キー（span_id / claim_{span} / block:span / agent claim ID）を
                # すべて同じ UUID に向ける。知識オブジェクト層では claim object も
                # 1行ずつ保存されるので、この map は **全 claim の agent ID** を覆う。
                keys = set(_claim_legacy_keys(saved)) | set(saved.get("legacy_ids") or [])
                for key in keys:
                    claim_id_map[key] = saved["claim_id"]
            ctx.result.claim_count = len(saved_claims)
            ctx.report_item("persist_claims_components_graph", 1, 3, "tables")

            # equation / evidence / derivation step / symbol を専用テーブルへ
            # （KO4: artifact にしか無い知識を残さない）。素材が無い種別だけスキップする。
            knowledge_stats = persist_knowledge_objects(
                document_id=ctx.document_id,
                run_id=ctx.run_id,
                equations=ctx.equations,
                evidence_registry=ctx.evidence,
                derivations=ctx.derivations,
                symbol_registry=ctx.symbol_registry,
            )

            id_map: dict[str, str] = {}
            if ctx.skip_component_persist:
                logger.warning(
                    "components persist skipped (validation errors): document=%s",
                    ctx.document_id,
                )
            else:
                id_map = persist_components(
                    document_id=ctx.document_id,
                    component_result=ctx.component_result,
                    course_id=ctx.course_id,
                    claim_id_map=claim_id_map,
                    # stable_key の材料（出典 block 集合）の解決に使う。
                    evidence_registry=ctx.evidence,
                    run_id=ctx.run_id,
                )
            ctx.report_item("persist_claims_components_graph", 2, 3, "tables")

            # 学ぶ単位（P2-1）。component の id_map が要るので components の**後**に呼ぶ。
            # components をスキップした run でも単位そのものは保存する（原案・章立て・
            # 中心命題・図は component の成否と独立に読める）。
            #
            # 派生表なので失敗しても run 全体を failed にしない（P2-R7）: claims /
            # components は既に別トランザクションで commit 済みで、それを「解析失敗」に
            # 見せると教員が再解析を回し、直前に確定した review_status まで巻き込む。
            # 失敗は ``skipped_kinds`` と同じ作法で artifact に正直に残す。
            try:
                knowledge_stats["learning_units"] = persist_learning_units(
                    document_id=ctx.document_id,
                    run_id=ctx.run_id,
                    skeleton=ctx.skeleton,
                    thesis=ctx.thesis,
                    component_result=ctx.component_result,
                    dsl=ctx.dsl,
                    figures=ctx.fig_tbl,
                    claim_id_map=claim_id_map,
                    component_id_map=id_map,
                    evidence_registry=ctx.evidence,
                )
            except Exception as exc:  # noqa: BLE001 - 派生表の失敗で run を落とさない
                logger.warning(
                    "learning_units persist failed (non-fatal): document=%s error=%s",
                    ctx.document_id, exc, exc_info=True,
                )
                knowledge_stats["learning_units"] = {
                    "units": 0,
                    "failed": True,
                    "error": str(exc),
                }

            if ctx.skip_graph_persist or ctx.skip_component_persist:
                logger.warning(
                    "component_graph persist skipped (validation errors): document=%s",
                    ctx.document_id,
                )
                # components を作り直した（新UUID）のに graph 保存だけスキップすると、
                # 旧UUIDを指す古い theory_component_graphs 行が残り、context_lens が
                # component の上位/下位を一切引けなくなる（古いグラフにノードが在るため
                # 「グラフ未保存」注記すら出ない stale 状態）。この不整合が生じるのは
                # 「components は再persist・graph はスキップ」の組み合わせのときだけなので、
                # その場合に限り古いグラフ行を明示削除して整合させる。
                # skip_component_persist（= components も未更新 → 旧 components + 旧 graph で
                # 整合済み）のときは触らない。
                if ctx.skip_graph_persist and not ctx.skip_component_persist:
                    delete_component_graph(ctx.document_id)
            else:
                persist_component_graph(
                    document_id=ctx.document_id,
                    component_id_map=id_map,
                    component_result=ctx.component_result,
                    dsl_result=ctx.dsl,
                    course_id=ctx.course_id,
                    component_graph_result=ctx.component_graph_result,
                    claim_id_map=claim_id_map,
                    narrative_result=ctx.narrative,
                    run_id=ctx.run_id,
                )
            ctx.save_artifact("persist_claims_components_graph", {
                "claims": ctx.result.claim_count,
                "components": ctx.result.component_count,
                "graph_skipped": ctx.skip_graph_persist or ctx.skip_component_persist,
                "components_skipped": ctx.skip_component_persist,
                "degraded_stages": ctx.degraded_stages,
                # ノード単位で debug に降格して保存したノード（空なら降格なし）。
                "graph_demoted_node_ids": list(ctx.graph_demoted_node_ids),
                # 知識オブジェクト（式・根拠・導出・記号）の保存件数（KO4）。
                "knowledge_objects": knowledge_stats,
            })
        except Exception as exc:
            logger.exception("persist_claims_components_graph stage failed for document=%s material=%s", ctx.document_id, ctx.material_id)
            raise PipelineStageError(
                "persist_claims_components_graph", str(exc), cause=exc
            ) from exc
    ctx.report_done("persist_claims_components_graph", {
        "claims": ctx.result.claim_count,
        "components": ctx.result.component_count,
        "total": 3,
        "processed": 3,
    })
    return ctx.finish_target_stage("persist_claims_components_graph", {"claims": ctx.result.claim_count, "components": ctx.result.component_count, "total": 3, "processed": 3})


#: パイプラインステージ ``theory_modules`` が builder に渡す artifact（§13.5）。
_THEORY_MODULE_INPUT_ARTIFACTS: tuple[str, ...] = (
    "derivation_chain",
    "equation_semantics",
    "claim_object_builder",
    "component_assembly",
)

#: ``theory_modules`` の skip 語彙（``persistable: false`` の ``skip_reason`` に加わるもの）。
THEORY_MODULES_SKIP_GRAPH_NOT_PERSISTED = "graph_not_persisted"


def _build_and_persist_theory_modules(ctx: PipelineContext) -> dict:
    """``theory_modules`` の本体（非致命）。戻り値はステージの artifact / stage_outputs。

    - 今回グラフが保存されていない（``skip_graph_persist`` / ``skip_component_persist``）→
      保存済みグラフは古い run のものなので SQL を発行しない（TM14）。
    - builder が ``persistable: false`` → その ``skip_reason`` で SQL を発行しない。
    - それ以外は ``persist_theory_modules`` で同期（``records: []`` なら全 live 行を superseded）。
    - 例外は warning に落として ``failed`` を記録し、run は completed のまま。

    件数は内部の報告で、教員 UI には出さない（既存の知識行と同じ）。構造の指紋は載せない（TM12）。
    """
    if ctx.skip_graph_persist or ctx.skip_component_persist:
        return {
            "status": "completed",
            "skipped_reason": THEORY_MODULES_SKIP_GRAPH_NOT_PERSISTED,
            "rule_version": THEORY_MODULE_RULE_VERSION,
        }
    try:
        artifacts = {
            name: ctx.artifact(name)
            for name in _THEORY_MODULE_INPUT_ARTIFACTS
            if ctx.artifact(name) is not None
        }
        equation_keys = equation_stable_key_map(ctx.document_id, artifacts.get("equation_semantics"))
        graph_json = load_stored_component_graph_json(ctx.document_id)
        module_records = build_theory_module_records(
            document_id=ctx.document_id,
            artifacts=artifacts,
            graph_json=graph_json,
            equation_stable_keys=equation_keys,
        )
        if not module_records.get("persistable"):
            return {
                "status": "completed",
                "skipped_reason": str(module_records.get("skip_reason") or ""),
                "rule_version": str(module_records.get("rule_version") or THEORY_MODULE_RULE_VERSION),
            }
        summary = persist_theory_modules(
            document_id=ctx.document_id,
            run_id=ctx.run_id,
            module_records=module_records,
        )
        return {"status": "completed", **summary}
    except Exception as exc:  # noqa: BLE001 - 派生表の失敗で run を落とさない
        logger.warning(
            "theory_modules stage failed (non-fatal): document=%s material=%s error=%s",
            ctx.document_id, ctx.material_id, exc, exc_info=True,
        )
        return {
            "status": "completed",
            "failed": True,
            "error": str(exc)[:500],
            "rule_version": THEORY_MODULE_RULE_VERSION,
        }


def _stage_theory_modules(ctx: PipelineContext) -> bool:
    # ── Stage 30: theory_modules (theory_module_layer_design.md §13.5).
    # Deterministic, non-LLM, non-fatal. Reads the stored graph_json (so it must
    # run after persist_claims_components_graph) and writes live rows that rule ⑤
    # of identity_candidates reads (so it must run before identity_candidates).
    # The stored rows are NOT the display source (TM11): GET .../theory-modules
    # stays a read-time derivation.
    if ctx.should_use_artifact("theory_modules"):
        payload = dict(ctx.artifact("theory_modules") or {})
        logger.info(
            "Resuming document pipeline: loaded theory_modules artifact for document %s",
            ctx.document_id,
        )
    else:
        ctx.report_start("theory_modules", total=1, unit="builder")
        payload = _build_and_persist_theory_modules(ctx)
        ctx.save_artifact("theory_modules", payload)
    ctx.report_done("theory_modules", dict(payload))
    return ctx.finish_target_stage("theory_modules", dict(payload))


def _stage_identity_candidates(ctx: PipelineContext) -> bool:
    # ── Stage 31: identity_candidates (concept_registry_design.md §6.2).
    # Registered at the very end, after persist_claims_components_graph: the
    # component rows / stable_keys / knowledge_symbols must already exist before
    # we can propose "this component is the same concept as that one". The stage
    # is deterministic (no LLM, no embedding calls — it reads stored vectors) and
    # non-fatal: a failure here never invalidates the analysis run, and every
    # candidate it writes is `candidate` for a teacher to confirm (KR2).
    identity_artifact = ctx.artifact("identity_candidates")
    if ctx.should_use_artifact("identity_candidates"):
        identity_payload = dict(identity_artifact or {})
        logger.info(
            "Resuming document pipeline: loaded identity_candidates artifact for document %s",
            ctx.document_id,
        )
    else:
        ctx.report_start("identity_candidates", total=1, unit="builder")
        try:
            from core.library.identity_candidates import run_identity_candidates

            identity_payload = run_identity_candidates(
                document_id=ctx.document_id, run_id=ctx.run_id
            )
            identity_payload.setdefault("status", "completed")
        except Exception as exc:
            logger.warning(
                "identity_candidates stage failed (non-fatal): document=%s material=%s error=%s",
                ctx.document_id, ctx.material_id, exc, exc_info=True,
            )
            identity_payload = {"status": "completed", "error": str(exc)}
        ctx.save_artifact("identity_candidates", identity_payload)
    ctx.report_done("identity_candidates", dict(identity_payload))
    return ctx.finish_target_stage("identity_candidates", dict(identity_payload))


VISUAL_EXPLAINER_SKIP_DISABLED = "disabled_by_setting"
VISUAL_EXPLAINER_SKIP_APPROVED = "human_approved_plates_exist"


def _build_visual_explainer(ctx: PipelineContext) -> dict:
    """``visual_explainer`` の本体（非致命）。戻り値はステージの artifact / stage_outputs。

    - 生成の入口は教員の「図解を作る」と同じ ``build_and_store_plates``（生成 → 機械検査 → 独立照合 → 保存）。
      素材は**今回の run の解析結果**を渡す（採用の切り替えは完了記録の時点で、ここではまだ前の run が採用中）。
    - 教員が承認した図のある教材では作り直さない（承認済みの図に別の候補の一式を並べない）。
    - 作り直しで倒れるのは候補だけ（承認済み・見送り済みは動かない = PV6）。
    - 設定 ``VISUAL_EXPLAINER_PIPELINE_ENABLED=false`` なら AI を呼ばず飛ばす。
    - 例外は warning に落とし、run は completed のまま。
    """
    try:
        from core.config import get_settings

        if not bool(getattr(get_settings(), "visual_explainer_pipeline_enabled", True)):
            return {"status": "completed", "skipped_reason": VISUAL_EXPLAINER_SKIP_DISABLED, "llm_calls": 0}
    except Exception:  # noqa: BLE001 — 設定が読めなければ既定（作る）
        pass
    try:
        from core.postgres import get_session as _pg_session
        from core.visual_explainer import store as _plate_store
        from core.visual_explainer.builder import build_and_store_plates

        session = _pg_session()
        try:
            approved = _plate_store.approved_plates_for_document(session, ctx.document_id)
        finally:
            session.close()
        if approved:
            return {"status": "completed", "skipped_reason": VISUAL_EXPLAINER_SKIP_APPROVED, "llm_calls": 0}
        user_id = ""
        try:
            from core.llm_usage.context import current_usage_context

            user_id = str(getattr(current_usage_context(), "user_id", "") or "")
        except Exception:  # noqa: BLE001 — 帰属が取れなければ未帰属で記録する
            user_id = ""
        artifacts = ctx.all_artifacts() if callable(ctx.all_artifacts) else None
        outcome = build_and_store_plates(
            ctx.document_id, user_id=user_id, artifacts=artifacts if isinstance(artifacts, dict) else None
        )
        return {
            "status": "completed",
            "result": str(outcome.get("status") or ""),
            "notice": str(outcome.get("notice") or ""),
            "verification_ran": bool(outcome.get("verification_ran")),
            "plates_saved": len(outcome.get("saved_ids") or []),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "visual_explainer stage failed (non-fatal): document=%s material=%s error=%s",
            ctx.document_id, ctx.material_id, exc, exc_info=True,
        )
        return {"status": "completed", "error": str(exc)}


def _stage_visual_explainer(ctx: PipelineContext) -> bool:
    # ── Stage 32: visual_explainer (paper_visual_explainer_design.md §21).
    # 末尾に置く: 主張の行（theory_claims_live）と理論モジュールが保存済みであること。LLM を呼ぶが、
    # 失敗しても解析 run を無効にしない。作るのは候補で、承認は教員（PV1）。
    if ctx.should_use_artifact("visual_explainer"):
        payload = dict(ctx.artifact("visual_explainer") or {})
        logger.info(
            "Resuming document pipeline: loaded visual_explainer artifact for document %s",
            ctx.document_id,
        )
    else:
        ctx.report_start("visual_explainer", total=1, unit="builder")
        payload = _build_visual_explainer(ctx)
        ctx.save_artifact("visual_explainer", payload)
    ctx.report_done("visual_explainer", dict(payload))
    return ctx.finish_target_stage("visual_explainer", dict(payload))


def _reference_health_snapshot(document_id: str) -> dict:
    """参照の健全性の検査時点の事実（知識の転用層 P4-3 / §6）。

    **新しいステージにはしない**（``_PIPELINE_STEPS`` を増やさない）。完了記録の
    直前に走る best-effort の後処理で、失敗しても「未確認」という事実を残すだけ
    （KT5: 解決済みフラグではない）。
    """
    from core.postgres import get_session as _pg_session
    from core.reference_health import check_document_references, unchecked_result

    session = None
    try:
        session = _pg_session()
        return check_document_references(session, document_id)
    except Exception:  # noqa: BLE001 — 検査は pipeline を止めない
        logger.warning(
            "reference health check skipped for document=%s", document_id, exc_info=True
        )
        try:
            return unchecked_result()
        except Exception:  # noqa: BLE001
            return {"status": "unchecked", "facts": [], "details": {}}
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass


def _llm_failures_snapshot(run_id: str | None) -> dict | None:
    """この run で失敗した LLM 呼び出しの事実（IK-0362）。失敗が無ければ ``None``。

    各ステージは AI 提供元の障害（課金残高切れ・利用上限など）を自分の縮退語彙で吸収し、
    run は completed になる。**完了判定は変えず**、U層の台帳（``llm_usage_events``）に
    残ったこの run の失敗行を集計して ``stage_outputs["llm_failures"]`` に残すだけ。
    G層 ``material.analysis_llm_failed`` がこれを読んで教員に再実行を道案内する。

    ``_reference_health_snapshot`` と同じく新しいステージにはしない best-effort の後処理で、
    どんな例外も run の状態を変えない（``None`` = 何も書かない）。
    """
    from core.llm_usage.run_failures import summarize_run_llm_failures
    from core.postgres import get_session as _pg_session

    session = None
    try:
        session = _pg_session()
        return summarize_run_llm_failures(session, run_id)
    except Exception:  # noqa: BLE001 — 要約は pipeline を止めない
        logger.warning("llm failure summary skipped for run=%s", run_id, exc_info=True)
        return None
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass


def _completion_llm_failures_outputs(run_id: str | None) -> dict:
    """完了記録の ``stage_outputs`` に足すブロック（失敗があるときだけ ``llm_failures`` キー）。"""
    try:
        block = _llm_failures_snapshot(run_id)
    except Exception:  # noqa: BLE001
        block = None
    if not block:
        return {}
    return {LLM_FAILURES_KEY: block}


def _completion_degradation_outputs(artifacts: Any, llm_failures_outputs: dict) -> dict:
    """完了記録の ``stage_outputs`` に足す縮退のスナップショット（IK-0715）。

    A層 agent が打ち切り・提供元障害で決定論の代替／空の成果に落ちた事実を、in-memory の
    artifact から ``core.analysis_degradation`` の 1 投影で導いて残す（教材一覧が大きな
    artifact を読み直さずに済むように）。新しいステージにはしない best-effort の後処理で、
    失敗しても何も書かない（読み手は「未確認」として扱う）。
    """
    try:
        from core.analysis_degradation import DEGRADATION_KEY, summarize_run_degradation

        summary = summarize_run_degradation(
            dict(llm_failures_outputs or {}),
            artifacts=artifacts if isinstance(artifacts, dict) else {},
        )
        return {DEGRADATION_KEY: summary}
    except Exception:  # noqa: BLE001 — 投影は pipeline を止めない
        logger.warning("analysis degradation snapshot skipped", exc_info=True)
        return {}


def _stage_completed(ctx: PipelineContext) -> None:
    # ── Stage 14: completed ────────────────────────────────────────────
    # IK-0362: AI 提供元の障害で欠けた呼び出しの事実（失敗が無ければ空 dict = 何も書かない）。
    llm_failures_outputs = _completion_llm_failures_outputs(ctx.run_id)
    # IK-0715: 決定論の代替・空の成果に落ちたステージの事実（llm_failures も同じ投影に入る）。
    degradation_outputs = _completion_degradation_outputs(
        ctx.all_artifacts() if callable(getattr(ctx, "all_artifacts", None)) else {},
        llm_failures_outputs,
    )
    upsert_analysis_run(
        run_id=ctx.run_id,
        document_id=ctx.document_id,
        material_id=ctx.material_id,
        cartridge_id=ctx.cartridge_id,
        status="completed",
        current_stage="completed",
        stage_outputs={
            **llm_failures_outputs,
            **degradation_outputs,
            "completed": {
                "chunks": ctx.result.chunk_count,
                "claims": ctx.result.claim_count,
                "components": ctx.result.component_count,
                "dsl_nodes": ctx.result.dsl_node_count,
                "dsl_edges": ctx.result.dsl_edge_count,
            },
            # 参照の健全性（P4-3）。stage_outputs は top-level shallow merge なので
            # 既存キーは壊さない。
            "reference_health": _reference_health_snapshot(ctx.document_id),
        },
    )
    # 初回 (initial) pipeline 完了時は、この Run を採用 (active) Run とする。
    # 再解析でも最新の completed initial run を active に進める（従来の
    # 「latest = 参照対象」挙動を維持）。revision Run はこの経路を通らず、
    # accept API でのみ optimistic に active を切り替える (#402)。
    # active pointer は best-effort: 失敗しても pipeline 自体は成功扱いにする。
    try:
        set_active_analysis_run(
            document_id=ctx.document_id,
            run_id=ctx.run_id,
            expected_run_id=get_active_analysis_run_id(document_id=ctx.document_id),
        )
    except Exception:
        logger.warning(
            "failed to set active analysis run for document=%s run=%s",
            ctx.document_id, ctx.run_id, exc_info=True,
        )
    ctx.result.final_stage = "completed"
    # D層 (D1-2): A層パイプライン完了後の後処理として認識的地位台帳を
    # 決定論的にバックフィルする（読むだけ・best-effort・失敗しても pipeline は成功扱い）。
    try:
        from core.doubt.ledger_builder import backfill_document_ledger

        backfill_document_ledger(document_id=ctx.document_id, course_id=ctx.course_id or "")
    except Exception:
        logger.warning(
            "epistemic ledger backfill skipped for document=%s", ctx.document_id, exc_info=True
        )
    # D層 (D2-1): 負荷度の再計算（非LLM・決定論的, best-effort）。
    try:
        from core.doubt.load_calculator import recompute_load_scores

        recompute_load_scores(document_ids=[ctx.document_id])
    except Exception:
        logger.warning(
            "load score recompute skipped for document=%s", ctx.document_id, exc_info=True
        )
    # D層 (D1-4): 検証スコープ候補の非同期 LLM 補助（P6: 同期パスに LLM を入れない）。
    try:
        from core.doubt.scope_candidates.worker import maybe_schedule_scope_candidates

        maybe_schedule_scope_candidates(document_id=ctx.document_id)
    except Exception:
        logger.warning(
            "scope candidate scheduling skipped for document=%s", ctx.document_id, exc_info=True
        )
    ctx.report_done("completed", {
        "chunks": ctx.result.chunk_count,
        "claims": ctx.result.claim_count,
        "components": ctx.result.component_count,
    }, run_status="completed")


# ---------------------------------------------------------------------------
# ステージ実行順序の正本。PIPELINE_STAGES と同じ順序（+ between-stage の決定論的
# 後処理フック。name=None で PIPELINE_STAGES に対応エントリが無いことを示す）。
#
# 各行の `llm_kind` / `model_policy` / `progress_unit` / `vision_optional` が
# 「このステージは何を呼ぶのか」の宣言で、判定用の集合はすべて下の導出定数に集約する
# （提案 §2-9。フィールドの意味は `PipelineStageDef` の docstring 参照）。
# ---------------------------------------------------------------------------
_PIPELINE_STEPS: list[PipelineStageDef] = [
    PipelineStageDef("save_pdf", _stage_save_pdf),
    PipelineStageDef("grobid_parse", _stage_grobid_parse, progress_unit="document"),
    # document_structure は structure-first（パーサ・レイアウト優先）。設計上は
    # 「曖昧な block のみ LLM 補助」だがその補助は未実装で、実態は決定論的。
    PipelineStageDef("document_structure", _stage_document_structure, progress_unit="document"),
    PipelineStageDef("figure_image_extraction", _stage_figure_image_extraction, progress_unit="builder"),
    PipelineStageDef("source_chunking", _stage_source_chunking, progress_unit="blocks"),
    PipelineStageDef(
        "source_embedding", _stage_source_embedding,
        llm_kind=LLM_KIND_EMBEDDING, progress_unit="chunks",
    ),
    # IK-1191: 各チャンクの日本語の要約（fast tier）と、その埋め込み。非致命。M層の
    # ステージ別選択の対象には入れない（model_policy=False。`GET /pipeline-stages` を変えない）。
    PipelineStageDef(
        "source_summary_ja", _stage_source_summary_ja,
        llm_kind=LLM_KIND_TEXT, progress_unit="chunks",
    ),
    PipelineStageDef(
        "paper_skeleton", _stage_paper_skeleton,
        llm_kind=LLM_KIND_TEXT, model_policy=True, progress_unit="llm_call",
    ),
    PipelineStageDef(
        "rhetorical_role", _stage_rhetorical_role,
        llm_kind=LLM_KIND_TEXT, model_policy=True, progress_unit="blocks",
    ),
    PipelineStageDef(
        "claim_qualification", _stage_claim_qualification,
        llm_kind=LLM_KIND_TEXT, model_policy=True, progress_unit="spans",
    ),
    # equation_semantics は基本テキスト LLM だが、再構成が必要な数式候補のみ切り出し
    # 画像を添付する（agents/equation_semantics/agent.py）。M層では text 扱い。
    PipelineStageDef(
        "equation_semantics", _stage_equation_semantics,
        llm_kind=LLM_KIND_TEXT, model_policy=True, progress_unit="equations",
        vision_optional=True,
    ),
    PipelineStageDef("evidence_registry", _stage_evidence_registry, progress_unit="builder"),
    PipelineStageDef(None, _hook_equation_evidence_backfill),
    PipelineStageDef("claim_object_builder", _stage_claim_object_builder, progress_unit="builder"),
    PipelineStageDef(None, _hook_claim_equation_canonicalization),
    PipelineStageDef("symbol_registry", _stage_symbol_registry, progress_unit="builder"),
    PipelineStageDef("derivation_chain", _stage_derivation_chain, progress_unit="builder"),
    PipelineStageDef(None, _hook_equation_claim_synthesis),
    # figure_table_semantics は caption-first の決定論処理。LLM enricher は任意で
    # 現状未配線のため llm_kind=none（model_policy も対象外）。
    PipelineStageDef("figure_table_semantics", _stage_figure_table_semantics, progress_unit="builder"),
    PipelineStageDef(
        "apparatus_semantics", _stage_apparatus_semantics,
        llm_kind=LLM_KIND_VISION, model_policy=True, progress_unit="builder",
    ),
    PipelineStageDef(
        "thesis_reconstruction", _stage_thesis_reconstruction,
        llm_kind=LLM_KIND_TEXT, model_policy=True, progress_unit="llm_call",
    ),
    PipelineStageDef(
        "dsl_linking", _stage_dsl_linking,
        llm_kind=LLM_KIND_TEXT, model_policy=True, progress_unit="llm_call",
    ),
    PipelineStageDef(None, _hook_claim_concept_grounding),
    PipelineStageDef(
        "dsl_embedding", _stage_dsl_embedding,
        llm_kind=LLM_KIND_EMBEDDING, progress_unit="embedding",
    ),
    PipelineStageDef(
        "component_assembly", _stage_component_assembly,
        llm_kind=LLM_KIND_TEXT, model_policy=True, progress_unit="llm_call",
    ),
    # component_graph は LLM を呼ぶ（agents/component_graph/agent.py が自ら
    # 「hybrid deterministic/LLM edge-building pipeline」と明記し LLM クライアントを
    # 持つ）が、M層のステージ別選択・使用モデル記録の対象からは歴史的に外れている
    # （model_policy=False）。集合に足すと `GET /pipeline-stages` の応答と
    # `PIPELINE_STAGE_LABELS` が変わる = オーナー判断が必要な挙動変更なので、
    # ここでは事実（llm_kind=text）と意図的除外（model_policy=False）を宣言するに留める。
    PipelineStageDef(
        "component_graph", _stage_component_graph,
        llm_kind=LLM_KIND_TEXT, progress_unit="llm_call",
    ),
    PipelineStageDef(
        "narrative_annotator", _stage_narrative_annotator,
        llm_kind=LLM_KIND_TEXT, model_policy=True, progress_unit="llm_call",
    ),
    PipelineStageDef(
        "contextual_explanation", _stage_contextual_explanation,
        llm_kind=LLM_KIND_TEXT, model_policy=True, progress_unit="builder",
    ),
    PipelineStageDef(
        "discuss_opening", _stage_discuss_opening,
        llm_kind=LLM_KIND_TEXT, model_policy=True, progress_unit="builder",
    ),
    PipelineStageDef(
        "landscape_placement", _stage_landscape_placement,
        llm_kind=LLM_KIND_TEXT, model_policy=True, progress_unit="builder",
    ),
    PipelineStageDef("course_mapping", _stage_course_mapping, progress_unit="builder"),
    PipelineStageDef("blueprint", _stage_blueprint, progress_unit="builder"),
    PipelineStageDef("export_validation", _stage_export_validation, progress_unit="gate"),
    PipelineStageDef(
        "persist_claims_components_graph", _stage_persist_claims_components_graph,
        progress_unit="tables",
    ),
    # 理論モジュール層 Phase 1（§13.5）。決定論（llm_kind=none / model_policy=False）。
    # 保存済みグラフを読み、規則 ⑤ のために identity_candidates より前に live 行を揃える。
    PipelineStageDef(
        "theory_modules", _stage_theory_modules, progress_unit="builder",
    ),
    # 概念レジストリ P3-6。決定論（llm_kind=none / model_policy=False）で、読むのは
    # 保存済みベクトルだけ（embedding API を呼ばない = KR5）。
    PipelineStageDef(
        "identity_candidates", _stage_identity_candidates, progress_unit="builder",
    ),
    # 論文の図解（paper_visual_explainer_design.md §21）。LLM を呼ぶ（llm_kind=text）が、モデルは
    # scene `visual_explainer` で決める（M層のステージ別選択の対象には入れない = model_policy=False）。
    PipelineStageDef(
        "visual_explainer", _stage_visual_explainer,
        llm_kind=LLM_KIND_TEXT, progress_unit="builder",
    ),
]


# ---------------------------------------------------------------------------
# ステージ判定用の導出集合（正本は上の `_PIPELINE_STEPS` の宣言。ここでリテラルの
# ステージ名を書かない）。
# ---------------------------------------------------------------------------

# options.models による run override / 使用モデル記録(M7)の対象ステージ
# （= `model_policy=True`。意味論は `PipelineStageDef.model_policy` の docstring 参照）。
LLM_STAGE_NAMES = frozenset(step.name for step in _PIPELINE_STEPS if step.name and step.model_policy)

# 後方互換エイリアス（Phase 4 で `LLM_STAGE_NAMES` へ昇格・公開。旧名を参照する
# 外部コードのための薄いエイリアスで、正本は `LLM_STAGE_NAMES`）。
_LLM_STAGE_NAMES = LLM_STAGE_NAMES

# 実際に LLM（text / vision）を呼ぶステージ。`LLM_STAGE_NAMES` の上位集合で、差分は
# M層の対象から意図的に外しているステージ（component_graph）。
LLM_CALLING_STAGE_NAMES = frozenset(
    step.name for step in _PIPELINE_STEPS
    if step.name and step.llm_kind in (LLM_KIND_TEXT, LLM_KIND_VISION)
)

def llm_stages_to_backfill(start_stage: str | None, artifacts: dict | None) -> list[str]:
    """``start_stage`` より前の LLM ステージのうち、artifact が無い（= restart で live 補完される）もの。

    restart は前段の artifact が欠けていると live 実行で補う（``note_backfilled_stage``）。
    非 LLM の段だけを流し直したい教員の意図に反して AI 呼び出し（費用）が黙って発生しないよう、
    route はこの一覧が空でなければ同意なしには走らせない（IK-1294）。純関数・PIPELINE_STAGES 順。
    """
    if not start_stage or start_stage not in PIPELINE_STAGES:
        return []
    start_index = PIPELINE_STAGES.index(start_stage)
    have = set((artifacts or {}).keys())
    return [
        stage
        for stage in PIPELINE_STAGES[:start_index]
        if stage in LLM_CALLING_STAGE_NAMES and stage not in have
    ]


def llm_stages_to_backfill_for_document(document_id: str, start_stage: str | None) -> list[str]:
    """restart の前の段で AI の補完が要るステージ（restart が読む最新 run の artifact で判定）。

    読めないときは空（止めない）。読むのは対象の LLM ステージの artifact だけ（重い成果を読まない）。
    """
    if not start_stage or start_stage not in PIPELINE_STAGES:
        return []
    wanted = [
        stage
        for stage in PIPELINE_STAGES[: PIPELINE_STAGES.index(start_stage)]
        if stage in LLM_CALLING_STAGE_NAMES
    ]
    if not wanted:
        return []
    try:
        from .persistence import document_run_artifacts

        # run の有無を見分けるため、必ず残る非 LLM の段（文書構造）も一緒に引く。
        probe = "document_structure"
        artifacts = document_run_artifacts(
            document_id, policy="latest", stages=[*wanted, probe]
        ) or {}
    except Exception:  # noqa: BLE001
        logger.warning("artifact lookup failed before restart (non-fatal)", exc_info=True)
        return []
    if not artifacts:
        return []  # run が無い（初回）— 補完ではなく通常の実行
    return llm_stages_to_backfill(start_stage, artifacts)


# vision LLM を主たる呼び出しとするステージ（`pipeline.vision` scene / vision
# capability の必須判定に使う。条件付き vision の `vision_optional` は含めない）。
VISION_STAGE_NAMES = frozenset(
    step.name for step in _PIPELINE_STEPS
    if step.name and step.llm_kind == LLM_KIND_VISION
)


def _instantiate(agent_class_or_instance):
    """class 渡しなら ()、instance 渡しならそのまま返す。"""
    if isinstance(agent_class_or_instance, type):
        return agent_class_or_instance()
    return agent_class_or_instance


def _component_assembly_artifact_reusable(
    component_result: Any,
    *,
    document_id: str,
    material_id: str,
) -> bool:
    """Decide whether a resumed component_assembly artifact may be reused.

    A deterministic-fallback artifact can never pass the export gate (#347), so
    reusing it would fail every resumed run at export_validation with the same
    hard error. Re-running the stage gives the LLM another chance, which is
    exactly what the gate error message instructs ("rerun component_assembly
    instead of persisting").
    """
    fallback_info = _component_assembly_fallback_info(component_result)
    if not fallback_info:
        return True
    logger.warning(
        "Resumed component_assembly artifact is a deterministic fallback "
        "(document=%s material=%s fallback_reason=%r original_failure_codes=%s); "
        "re-running component_assembly instead of reusing it",
        document_id, material_id,
        fallback_info["fallback_reason"],
        fallback_info["original_failure_codes"],
    )
    return False


def _component_assembly_fallback_info(component_result: Any) -> dict | None:
    """Detect a deterministic-fallback component_assembly result (#347).

    Works for both freshly built results and results reloaded from a stage
    artifact: the diagnostics carry fallback_reason, and each fallback
    component carries maturity_source="deterministic_fallback".
    """
    diagnostics = getattr(component_result, "diagnostics", {}) or {}
    fallback_components = [
        c for c in (getattr(component_result, "components", []) or [])
        if str(getattr(c, "maturity_source", "") or "") == "deterministic_fallback"
    ]
    fallback_reason = str(diagnostics.get("fallback_reason") or "")
    if not fallback_reason and not fallback_components:
        return None
    if not fallback_reason and fallback_components:
        fallback_reason = str(getattr(fallback_components[0], "fallback_reason", "") or "unknown")
    return {
        "fallback": True,
        "fallback_reason": fallback_reason,
        "original_failure_codes": list(diagnostics.get("original_failure_codes") or []),
        "fallback_component_count": len(fallback_components),
    }


def _summarize_export_validation_errors(validation_result_dict: dict, limit: int = 3) -> str:
    errors = validation_result_dict.get("errors") or []
    if not isinstance(errors, list) or not errors:
        return ""
    parts: list[str] = []
    for error in errors[:limit]:
        if not isinstance(error, dict):
            continue
        code = str(error.get("code") or "UNKNOWN")
        message = str(error.get("message") or "").strip()
        parts.append(f"{code}: {message}" if message else code)
    if not parts:
        return ""
    suffix = f"; first_errors={parts}"
    if len(errors) > limit:
        suffix += f" (+{len(errors) - limit} more)"
    return suffix


def _to_plain_data(value: Any) -> Any:
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return value.to_dict()
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, list):
        return [_to_plain_data(v) for v in value]
    if isinstance(value, dict):
        return {k: _to_plain_data(v) for k, v in value.items()}
    return value


def _record_document_completeness(
    *,
    structure: Any,
    evidence: Any,
    equations: Any,
    document_id: str,
    save_artifact,
) -> dict:
    """Compute, persist, and propagate document completeness (#366 / #420).

    Runs at the DocumentStructure / equation_semantics / EvidenceRegistry exit.
    The equation_semantics result is passed through so equation artifact coverage
    reflects the real EquationRecords; without it the saved ``document_completeness``
    artifact would be permanently incomplete for any TeX document with math.
    Returns the report. Best-effort propagation onto ``structure``.
    """
    from .completeness import analyze_document_completeness

    report = analyze_document_completeness(
        _to_plain_data(structure),
        _to_plain_data(evidence),
        document_id=document_id,
        equations=_to_plain_data(equations),
    )
    save_artifact("document_completeness", report)
    if not report.get("complete", True):
        reasons = report.get("review_reasons") or []
        logger.warning(
            "document %s ingest looks incomplete: %s", document_id, reasons,
        )
        _propagate_completeness_to_structure(structure, reasons)
        save_artifact("document_structure", structure)
    return report


def _propagate_completeness_to_structure(structure: Any, review_reasons: list) -> None:
    """Attach document-completeness failures to structure.validation_issues (#366).

    Adds one warning ValidationIssue per completeness review reason (deduped by
    rule_id) so the signal propagates to downstream stages and the export
    validation gate instead of living only in a side artifact. Severity is
    ``warning`` — an incomplete ingest blocks publish-ready but is not a hard
    error. Best-effort: never raises into the pipeline.
    """
    issues = getattr(structure, "validation_issues", None)
    if issues is None:
        return
    try:
        from episteme_graph.agents.document_structure.schema import ValidationIssue
    except Exception:
        return
    existing = {getattr(i, "rule_id", None) for i in issues}
    for reason in review_reasons or []:
        rule_id = f"document_completeness_{reason}"
        if rule_id in existing:
            continue
        issues.append(ValidationIssue(
            rule_id=rule_id,
            severity="warning",
            message=f"document ingest completeness: {reason}",
        ))
        existing.add(rule_id)


def _from_source_chunks(value: list[dict]) -> list:
    from .chunker import SourceChunk

    return [
        SourceChunk(
            chunk_index=int(v.get("chunk_index", i)),
            section_id=v.get("section_id"),
            block_ids=list(v.get("block_ids") or []),
            page_start=int(v.get("page_start") or 1),
            page_end=int(v.get("page_end") or v.get("page_start") or 1),
            text=v.get("text") or "",
            metadata=dict(v.get("metadata") or {}),
            formulas=list(v.get("formulas") or []),
        )
        for i, v in enumerate(value or [])
    ]


def _from_agent_dict(stage: str, value: dict) -> Any:
    if stage == "document_structure":
        from episteme_graph.agents.document_structure.schema import DocumentStructureResult
        return DocumentStructureResult.from_dict(value)
    if stage == "paper_skeleton":
        from episteme_graph.agents.paper_skeleton.schema import PaperSkeletonResult
        return PaperSkeletonResult.from_dict(value)
    if stage == "rhetorical_role":
        from episteme_graph.agents.rhetorical_role.schema import RhetoricalRoleResult
        return RhetoricalRoleResult.from_dict(value)
    if stage == "claim_qualification":
        from episteme_graph.agents.claim_qualification.schema import ClaimQualificationResult
        return ClaimQualificationResult.from_dict(value)
    if stage == "equation_semantics":
        from episteme_graph.agents.equation_semantics.schema import EquationSemanticsResult
        return EquationSemanticsResult.from_dict(value)
    if stage == "thesis_reconstruction":
        from episteme_graph.agents.thesis_reconstruction.schema import ThesisReconstructionResult
        return ThesisReconstructionResult.from_dict(value)
    if stage == "dsl_linking":
        from episteme_graph.agents.dsl_linking.schema import DSLLinkingResult
        return DSLLinkingResult.from_dict(value)
    if stage == "component_assembly":
        from episteme_graph.agents.component_assembly.schema import ComponentAssemblyResult
        return ComponentAssemblyResult.from_dict(value)
    if stage == "component_graph":
        from episteme_graph.agents.component_graph.schema import ComponentGraphResult
        return ComponentGraphResult.from_dict(value)
    if stage == "narrative_annotator":
        from episteme_graph.agents.narrative_annotator.schema import NarrativeAnnotationResult
        return NarrativeAnnotationResult.from_dict(value)
    if stage == "evidence_registry":
        from episteme_graph.agents.evidence_registry.schema import EvidenceRegistryResult
        return EvidenceRegistryResult.from_dict(value)
    if stage == "claim_object_builder":
        from episteme_graph.agents.claim_object_builder.schema import ClaimObjectBuildResult
        return ClaimObjectBuildResult.from_dict(value)
    if stage == "symbol_registry":
        from episteme_graph.agents.symbol_registry.schema import SymbolRegistryResult
        return SymbolRegistryResult.from_dict(value)
    if stage == "derivation_chain":
        from episteme_graph.agents.derivation_chain.schema import DerivationChainResult
        return DerivationChainResult.from_dict(value)
    if stage == "figure_table_semantics":
        # FigureTableSemanticsResult lacks from_dict; use raw dict for resume.
        return value
    if stage == "apparatus_semantics":
        # 画像パイプライン §5: skipped_by_option / エラー時は素の placeholder dict
        # (document_id を持たない) を artifact に保存しているため、正規の
        # ApparatusSemanticsResult とは区別して None を返す（呼び出し側が
        # component_assembly へ渡さないよう判定できるようにする）。
        if not isinstance(value, dict) or "document_id" not in value or "apparatus_records" not in value:
            return None
        from episteme_graph.agents.apparatus_semantics.schema import ApparatusSemanticsResult
        return ApparatusSemanticsResult.from_dict(value)
    if stage == "course_mapping":
        # CourseMappingResult lacks from_dict; use raw dict for resume.
        return value
    if stage == "blueprint":
        from episteme_graph.agents.blueprint.schema import BlueprintResult
        return BlueprintResult.from_dict(value)
    return value


# ---------------------------------------------------------------------------
# Helpers for the deterministic / cross-link agents
# ---------------------------------------------------------------------------


def _resolve_agent_factory(agent_classes: dict, key: str, default_factory):
    """Pick agent class from the merged dict, or fall back to default_factory().

    Tests may inject a partial ``agents`` dict that omits the deterministic
    builders; we still want them to run so artifacts are populated.
    """
    cls = agent_classes.get(key)
    if cls is None:
        return default_factory()
    return _instantiate(cls)


def _build_evidence_registry(
    *,
    agent_classes: dict,
    document_id: str,
    cartridge_id: str | None,
    structure: Any,
    qualified: Any,
    equations: Any,
    roles: Any = None,
):
    from episteme_graph.agents.evidence_registry.builder import EvidenceRegistryBuilder

    builder_cls = agent_classes.get("EvidenceRegistryBuilder") or EvidenceRegistryBuilder
    builder = builder_cls(structure)

    seen_block_ids: set[str] = set()

    # Register evidence for each accepted qualified span.
    for span in getattr(qualified, "qualified_spans", []) or []:
        block_id = getattr(span, "block_id", None)
        if not block_id or block_id in seen_block_ids:
            continue
        qual = getattr(span, "qualification", {}) or {}
        if isinstance(qual, dict) and qual.get("status") not in (None, "accepted"):
            continue
        parent_evidence_id = builder.add_for_block(
            block_id,
            evidence_role="source_quote",
            review_note=getattr(span, "reason", "") or "",
        )
        # Sentence-level records (issue #363) so atomic claims can cite the
        # exact supporting sentence instead of the whole block.
        if parent_evidence_id:
            builder.add_sentences_for_block(
                block_id, parent_evidence_id=parent_evidence_id
            )
        seen_block_ids.add(block_id)

    # Register evidence for each equation block.
    for record in getattr(equations, "equations", []) or []:
        block_id = _equation_block_id(record)
        if not block_id or block_id in seen_block_ids:
            continue
        builder.add_for_block(block_id, evidence_role="equation_quote")
        seen_block_ids.add(block_id)

    # Register evidence for figure/table caption blocks from structure.
    for block in getattr(structure, "blocks", []) or []:
        block_type = getattr(block, "block_type", None)
        block_id = getattr(block, "block_id", None)
        if not block_id or block_id in seen_block_ids:
            continue
        if block_type == "figure_caption":
            builder.add_for_block(block_id, evidence_role="figure_caption_quote")
            seen_block_ids.add(block_id)
        elif block_type == "table_caption":
            builder.add_for_block(block_id, evidence_role="table_caption_quote")
            seen_block_ids.add(block_id)

    registry = builder.build(document_id=document_id, cartridge_id=cartridge_id)
    # RhetoricalRole span offsets vs evidence spans (issue #363).
    if roles is not None:
        from episteme_graph.agents.evidence_registry.builder import check_span_alignment

        check_span_alignment(roles, registry)
    return registry


def _empty_evidence_registry(document_id: str, cartridge_id: str | None):
    from episteme_graph.agents.evidence_registry.schema import EvidenceRegistryResult

    return EvidenceRegistryResult(
        document_id=document_id,
        cartridge_id=cartridge_id,
        records=[],
        validation_issues=[],
    )


def _claim_concept_inputs(ctx: PipelineContext) -> tuple[Any, dict | None]:
    """``ClaimObjectBuilder`` へ渡す ``(concept_resolver, cartridge_ontology)``。

    主張の概念接地（``claim_concept_grounding_design.md`` §5・案 B の前段）。辞書が
    空なら ``(None, None)`` を返して**従来どおり**（辞書なし）に縮退する。
    ``cartridge_ontology`` は cartridge が実際に解決できたときだけ渡す（builder の
    ``_concepts_are_cartridge_backed`` が従来の設計どおり効く。空 cartridge では
    読まない = 既定カートリッジへ縮退させない規律）。辞書の組み立てで落ちても
    解析は止めない（fail-soft）。
    """
    try:
        from core.library import concept_dictionary as _concept_dictionary

        dictionary = _concept_dictionary.build_concept_dictionary(
            cartridge_id=ctx.cartridge_id
        )
        if not dictionary:
            return None, None
        ontology = _concept_dictionary.cartridge_ontology_for(ctx.cartridge_id)
        if ontology is None:
            # CG3（概念は候補・確定は人間）: A層 builder の既存規則
            # ``_concepts_are_cartridge_backed`` は「ontology が空で resolver がある」
            # と無条件に True を返し、atomic × source_backed の claim の
            # concept_assignment_status を source_backed へ上げる。レジストリ辞書だけ
            # の run でそれが起きないよう、別名・型が空で出所だけを持つ**非空**の
            # ontology を渡す（既知集合が空 → inferred に留まる）。A層は非改変。
            ontology = _concept_dictionary.REGISTRY_ONLY_ONTOLOGY
        logger.info(
            "Claim concept dictionary ready for document %s: %d concept(s)",
            ctx.document_id, len(dictionary),
        )
        return _concept_dictionary.make_concept_resolver(dictionary), copy.deepcopy(ontology)
    except Exception:
        logger.warning(
            "claim concept dictionary unavailable (non-fatal): document=%s",
            ctx.document_id, exc_info=True,
        )
        return None, None


def _build_claim_objects(
    *,
    agent_classes: dict,
    document_id: str,
    cartridge_id: str | None,
    qualified: Any,
    equations: Any,
    evidence: Any,
    document_structure: Any = None,
    concept_resolver: Any = None,
    cartridge_ontology: dict | None = None,
):
    from episteme_graph.agents.claim_object_builder.builder import ClaimObjectBuilder

    builder_cls = agent_classes.get("ClaimObjectBuilder") or ClaimObjectBuilder
    equation_index: dict[str, Any] = {}
    for record in getattr(equations, "equations", []) or []:
        eq_id = getattr(record, "equation_id", None)
        if eq_id:
            equation_index[eq_id] = record

    builder = builder_cls(
        evidence_registry=evidence,
        equation_index=equation_index,
        cartridge_ontology=cartridge_ontology,
        equation_semantics_result=equations,
        document_structure=document_structure,
        concept_resolver=concept_resolver,
    )
    spans = list(getattr(qualified, "qualified_spans", []) or [])
    return builder.build(
        document_id=document_id,
        qualified_spans=spans,
        cartridge_id=cartridge_id,
    )


def _empty_claim_object_result(document_id: str, cartridge_id: str | None):
    from episteme_graph.agents.claim_object_builder.schema import ClaimObjectBuildResult

    return ClaimObjectBuildResult(
        document_id=document_id,
        cartridge_id=cartridge_id,
        claims=[],
        validation_issues=[],
    )


def _claim_equation_link_index(claim_objects: Any) -> dict[str, list[str]]:
    """``equation_id -> [claim_id, ...]`` from claim_object_builder.

    Single source of truth for the DerivationChainAgent's ``claim_link_index``
    contract: the agent joins a step's *output* equation ids through this index
    to fill ``required_claim_ids``. Built both when the agent runs
    (``_build_derivation_chains``) and when the synthesis hook back-fills the
    already-built chains (``_backfill_derivation_claim_refs``, which also joins
    the *input* equation ids so ``system_level`` steps — whose output list can be
    empty — are covered) — the index itself must stay identical, so do not
    re-implement it inline.
    """
    index: dict[str, list[str]] = {}
    for claim in getattr(claim_objects, "claims", []) or []:
        cid = getattr(claim, "claim_id", None)
        if not cid:
            continue
        for eq_id in getattr(claim, "equation_ids", []) or []:
            index.setdefault(eq_id, []).append(cid)
    return index


def _build_derivation_chains(
    *,
    agent_classes: dict,
    cartridge_id: str | None,
    equations: Any,
    claim_objects: Any,
    evidence: Any = None,
):
    from episteme_graph.agents.derivation_chain.agent import DerivationChainAgent

    agent = _resolve_agent_factory(
        agent_classes, "DerivationChainAgent", DerivationChainAgent
    )

    claim_link_index = _claim_equation_link_index(claim_objects)

    return agent.run(
        equations=equations,
        cartridge_id=cartridge_id,
        claim_link_index=claim_link_index,
        claim_build_result=claim_objects,
        evidence_registry=evidence,
    )


def _canonicalize_equation_claim_links(equations: Any, claim_objects: Any) -> list[dict]:
    """Strip provisional claim refs from equation_semantics (issue #340).

    Resolves each equation's ``linked_claim_ids`` against the final claim set
    produced by claim_object_builder, dropping any that don't resolve and
    recording them as warning-level validation issues on the equations result.
    Returns the dropped-ref report (empty when nothing changed).
    """
    from episteme_graph.agents.equation_semantics.schema import (
        ValidationIssue as EqValidationIssue,
    )
    from episteme_graph.agents.id_canonicalization import (
        canonicalize_equation_claim_links,
    )

    dropped = canonicalize_equation_claim_links(equations, claim_objects)
    for entry in dropped:
        equations.validation_issues.append(EqValidationIssue(
            rule_id="unresolved_claim_ref_dropped",
            severity="warning",
            message=(
                f"equation {entry['equation_id']!r} dropped provisional claim ref(s) "
                f"not present in claims.json: {entry['dropped_claim_ids']}"
            ),
            field=entry["equation_id"],
        ))
    return dropped


def _canonicalize_derivation_claim_refs(derivations: Any, claim_objects: Any) -> list[dict]:
    """Strip provisional claim refs from derivation_chain steps (issue #340).

    Resolves every step's claim reference fields against the final claim set,
    dropping unresolved refs and recording them as warning-level validation
    issues on the derivation result. Returns the dropped-ref report.
    """
    from episteme_graph.agents.derivation_chain.schema import (
        ValidationIssue as DerivValidationIssue,
    )
    from episteme_graph.agents.id_canonicalization import (
        canonicalize_derivation_claim_refs,
    )

    dropped = canonicalize_derivation_claim_refs(derivations, claim_objects)
    for entry in dropped:
        derivations.validation_issues.append(DerivValidationIssue(
            rule_id="unresolved_claim_ref_dropped",
            severity="warning",
            message=(
                f"derivation {entry['derivation_id']!r} step {entry['step_id']!r} "
                f"dropped provisional claim ref(s) not present in claims.json: "
                f"{entry['dropped_claim_ids']}"
            ),
            field=entry["derivation_id"],
        ))
    return dropped


def _empty_derivation_chain_result(document_id: str, cartridge_id: str | None):
    from episteme_graph.agents.derivation_chain.schema import DerivationChainResult

    return DerivationChainResult(
        document_id=document_id,
        cartridge_id=cartridge_id,
        chains=[],
        validation_issues=[],
    )


def _synthesize_equation_claims(*, equations: Any, derivations: Any, claim_objects: Any) -> list:
    """Synthesise equation/derivation-backed atomic claims (issue #388).

    Returns new ClaimObjectRecord objects to append to the claim artifact. The
    previously synthesised claims are rebuilt deterministically from index 1
    instead of being duplicated, so a resumed run does not collide IDs.

    ``claim_objects`` is only mutated once the synthesis has actually produced a
    replacement set: stripping the old ``synth_claim_*`` records up front would
    leave the context (and everything downstream, notably the step ⇄ claim
    back-fill) reading a claim set with live references missing whenever the
    synthesiser raises or returns nothing.
    """
    from episteme_graph.agents.claim_object_builder.equation_claim_synthesis import (
        synthesize_equation_claims,
    )

    existing = list(getattr(claim_objects, "claims", []) or [])
    prose_claims = [c for c in existing if not str(getattr(c, "claim_id", "")).startswith("synth_claim_")]
    synthesized = synthesize_equation_claims(
        equations,
        derivations=derivations,
        existing_claims=prose_claims,
        start_index=1,
    )
    if synthesized:
        claim_objects.claims = prose_claims
    return synthesized


def _step_claim_ref_snapshot(step: Any, fields: tuple[str, ...]) -> tuple:
    """Comparable snapshot of a step's claim reference fields (change detection)."""
    return tuple(
        tuple(str(v) for v in (getattr(step, name, None) or []))
        for name in fields
    )


def _backfill_derivation_claim_refs(*, derivations: Any, claim_objects: Any) -> dict[str, int]:
    """Re-link derivation steps to the *final* claim set (鶏と卵の順序欠陥の是正).

    ``derivation_chain`` は ``claim_object_builder`` の直後・equation claim 合成の
    **前**に走るため、式由来の合成 claim（``synth_claim_*``）は agent 自身には
    決して結べない。散文 claim に ``equation_ids`` が付かない文書では、その結果
    全 step の ``required_claim_ids`` が空のままになり、理論操作グラフのノードが
    claim 未接続で出る（restart 時だけ、前回 artifact に残った合成 claim で
    偶然結べていた）。

    2段で処理する:

    1. **追加**: 合成後の claim 集合で作った ``equation_id -> claim_id`` 索引
       （``_claim_equation_link_index``）から、step の出力式**および入力式**に
       紐づく claim を ``required_claim_ids`` へ additive に足す。agent の
       ``_walk_back`` 規則は出力式のみだが、``chain_type="system_level"`` の step は
       出力式が空になり得るため入力式からも引く（既存参照の保持と同じく additive
       なので害がない）。本関数が**追加**するのは ``required_claim_ids`` だけで、
       ``input_claim_ids`` / ``output_claim_ids`` には書き足さない（それらは
       ``_build_claim_chains`` / system_derivation が埋める agent 側の領分）。
    2. **掃除**: ``_canonicalize_derivation_claim_refs`` に委譲し、legacy 形式 id
       （``claim:blk:span``）の正規 id への remap と、最終 claim 集合に解決できない
       参照（旧版合成の stale な ID 等）の除去を行う。掃除は step の claim 参照
       4フィールドすべてに及び、落とした参照は canonicalization と同じ
       ``unresolved_claim_ref_dropped`` の ValidationIssue として記録される
       （黙って捨てない = P4）。

    このバックフィルが回復するのはノードの **claim 接続**（``linked_claim_ids``）
    であって強い backing ではない。合成 claim は ``support_status="equation_backed"``
    で ``_STRONG_BACKING_SUPPORT_STATUSES``（``source_backed`` のみ）の外なので
    ``evidence_text`` が供給されず、ノードには ``missing_atomic_claim`` が残る。
    これは「空の evidence を強い backing にしない」#306 設計の意図した帰結。

    既知の限界: 位置決めの synth id（``synth_claim_0001`` など）が別の式へ再割り当て
    された場合、id としては解決してしまうので検出できない（canonicalization 自体と
    同じ限界）。

    Returns a report dict (``{"steps_changed", "refs_added", "refs_dropped"}``);
    ``steps_changed == 0`` means nothing was rewritten (2回目の呼び出しは no-op)。
    """
    # 掃除対象フィールドの正本は id_canonicalization 側（ここで別表を作らない）。
    from episteme_graph.agents.id_canonicalization import (
        _DERIVATION_STEP_CLAIM_FIELDS as CLAIM_REF_FIELDS,
    )

    report = {"steps_changed": 0, "refs_added": 0, "refs_dropped": 0}
    steps = [
        step
        for chain in (getattr(derivations, "chains", []) or [])
        for step in (getattr(chain, "steps", []) or [])
    ]
    if not steps:
        return report

    before = [_step_claim_ref_snapshot(step, CLAIM_REF_FIELDS) for step in steps]

    # ① 追加（出力式 ∪ 入力式 → claim）
    claim_link_index = _claim_equation_link_index(claim_objects)
    for step in steps:
        linked: list[str] = []
        equation_ids = (
            list(getattr(step, "output_equation_ids", []) or [])
            + list(getattr(step, "input_equation_ids", []) or [])
        )
        for eq_id in equation_ids:
            linked.extend(claim_link_index.get(eq_id, []))
        if not linked:
            continue
        current = [str(cid) for cid in (getattr(step, "required_claim_ids", []) or [])]
        updated = sorted(set(current) | set(linked))
        if updated != current:
            step.required_claim_ids = updated
            report["refs_added"] += len(set(updated) - set(current))

    # ② 掃除（legacy remap + 未解決の除去 + ValidationIssue 記録）
    for entry in _canonicalize_derivation_claim_refs(derivations, claim_objects):
        report["refs_dropped"] += len(entry.get("dropped_claim_ids") or [])

    for step, snapshot in zip(steps, before):
        if _step_claim_ref_snapshot(step, CLAIM_REF_FIELDS) != snapshot:
            report["steps_changed"] += 1
    return report


def _evidence_ids_by_block(evidence: Any) -> dict[str, list[str]]:
    """``block_id -> [evidence_id, ...]``（EvidenceRegistry の実 ID 索引）。

    figure/table の caption リンク（``_build_figure_table_semantics``）と式 ⇄ evidence の
    バックフィル（``_backfill_equation_evidence_refs``）が同じ索引を使う。
    ``EquationSemanticsResult.to_equations_export`` の enrichment 規則と同一
    （block 単位・出現順）なので、export と graph が別の evidence を見ることはない。
    """
    index: dict[str, list[str]] = {}
    for record in getattr(evidence, "records", []) or []:
        block_id = str(getattr(getattr(record, "source", None), "block_id", "") or "").strip()
        ev_id = str(getattr(record, "evidence_id", "") or "").strip()
        if block_id and ev_id and ev_id not in index.setdefault(block_id, []):
            index[block_id].append(ev_id)
    return index


def _equation_block_id(record: Any) -> str:
    """EquationRecord の出所 block_id（``source_extraction.source_location`` が正）。"""
    src = getattr(record, "source_extraction", None)
    loc = getattr(src, "source_location", None) if src else None
    block_id = (loc.get("block_id") if isinstance(loc, dict) else None) or getattr(
        record, "block_id", None
    )
    return str(block_id or "").strip()


def _backfill_equation_evidence_refs(*, equations: Any, evidence: Any) -> dict[str, int]:
    """式 ⇄ evidence の結線を決定論的に補う（LLM を呼ばない）。

    ``EquationSemantics.source_evidence_ids`` は LLM 出力フィールドだが
    ``equation_semantics`` の prompt / validator はこの項目を一切要求しないため、
    実際には**常に空**で agent を出る（``_make_provisional_record`` も空固定）。
    式ブロックの逐語 evidence（``evidence_role="equation_quote"``、
    ``_build_evidence_registry`` が式ブロックごとに必ず登録する）は
    ``to_equations_export(evidence_index=...)`` の中でしか結ばれておらず、
    その enrichment は **export ルートにしか流れていなかった**。

    結果として derivation_chain の step（``current_record.semantics.source_evidence_ids``
    をそのまま持つ）と、そこから作られる理論操作グラフの全ノードが
    ``linked_evidence_ids`` 空 = ``missing_evidence_link`` で出ていた（本来
    evidence は登録済みで、結線だけが欠けている＝処理の欠陥）。

    ここで export と同じ block 単位の索引を使って式レコード側に還流させるので、
    以降の consumer（derivation_chain / symbol_registry / component_assembly /
    equation claim 合成 / component_graph）が同じ evidence を見る。既存値は
    保持（additive・union）で、索引に無い式は空のまま（捏造しない）。

    Returns ``{"equations_changed", "refs_added"}``; 2回目の呼び出しは no-op。
    """
    report = {"equations_changed": 0, "refs_added": 0}
    records = list(getattr(equations, "equations", []) or [])
    if not records:
        return report
    index = _evidence_ids_by_block(evidence)
    if not index:
        return report
    for record in records:
        sem = getattr(record, "semantics", None)
        if sem is None:
            continue
        block_id = _equation_block_id(record)
        linked = index.get(block_id) or []
        if not linked:
            continue
        current = [str(v) for v in (getattr(sem, "source_evidence_ids", None) or [])]
        updated = sorted(set(current) | set(linked))
        if updated != current:
            sem.source_evidence_ids = updated
            report["equations_changed"] += 1
            report["refs_added"] += len(set(updated) - set(current))
    return report


def _backfill_derivation_evidence_refs(*, derivations: Any, equations: Any) -> dict[str, int]:
    """derivation step ⇄ evidence の結線を式経由で補う（決定論・LLM 非使用）。

    step の ``source_evidence_ids`` は ``DerivationChainAgent`` が式レコードの
    ``semantics.source_evidence_ids`` から写すだけなので、①その式側が空だった run
    （``_backfill_equation_evidence_refs`` 以前の artifact からの resume）②claim 由来の
    chain 以外は、step の evidence が空のまま残る。step の入出力式の逐語 evidence を
    additive に補い、理論操作グラフのノードが ``missing_evidence_link`` のまま出るのを
    防ぐ。式が evidence を持たない step は空のまま（捏造しない）。

    Returns ``{"steps_changed", "refs_added"}``; 2回目の呼び出しは no-op。
    """
    report = {"steps_changed": 0, "refs_added": 0}
    steps = [
        step
        for chain in (getattr(derivations, "chains", []) or [])
        for step in (getattr(chain, "steps", []) or [])
    ]
    if not steps:
        return report
    evidence_by_equation: dict[str, list[str]] = {}
    for record in getattr(equations, "equations", []) or []:
        eq_id = str(getattr(record, "equation_id", "") or "").strip()
        sem = getattr(record, "semantics", None)
        if not eq_id or sem is None:
            continue
        ev_ids = [str(v) for v in (getattr(sem, "source_evidence_ids", None) or []) if str(v or "").strip()]
        if ev_ids:
            evidence_by_equation[eq_id] = ev_ids
    if not evidence_by_equation:
        return report
    for step in steps:
        linked: list[str] = []
        equation_ids = (
            list(getattr(step, "output_equation_ids", None) or [])
            + list(getattr(step, "input_equation_ids", None) or [])
        )
        for eq_id in equation_ids:
            linked.extend(evidence_by_equation.get(str(eq_id), []))
        if not linked:
            continue
        current = [str(v) for v in (getattr(step, "source_evidence_ids", None) or [])]
        updated = sorted(set(current) | set(linked))
        if updated != current:
            step.source_evidence_ids = updated
            report["steps_changed"] += 1
            report["refs_added"] += len(set(updated) - set(current))
    return report


def _build_figure_table_semantics(
    *,
    agent_classes: dict,
    cartridge_id: str | None,
    structure: Any,
    evidence: Any,
    claim_objects: Any,
    qualified: Any = None,
    language: str | None = None,
):
    from episteme_graph.agents.figure_table_semantics.agent import (
        FigureTableSemanticsAgent,
    )

    agent = _resolve_agent_factory(
        agent_classes, "FigureTableSemanticsAgent", FigureTableSemanticsAgent
    )

    # block_id -> [evidence_id, ...] for caption blocks.
    evidence_index = _evidence_ids_by_block(evidence)

    # claim_link_index: block_id -> [claim_id, ...] (F1 cross-link contract).
    #
    # The agent's mention cross-link pass (figure_table_semantics/crosslink.py)
    # looks this index up with *block ids*, but ClaimObjectRecord only stores
    # rhetorical-role span ids ("span_001"-style) in source_span_ids. Those span
    # ids are generated per block and routinely repeat across blocks, so two
    # joins back to the source block are used here:
    #   (1) claim.source_evidence_ids -> evidence record's block_id
    #       (unambiguous: evidence ids are unique and block-scoped, and the
    #       builder resolves a claim's evidence strictly from its own block);
    #   (2) span_id -> block_id via claim_qualification's QualifiedSpanRecord,
    #       used only when the span id maps to exactly one block.
    # A span id that is unknown or ambiguous (maps to multiple blocks) keeps its
    # raw span_id key so no information is dropped (P4); such keys simply never
    # match a body-paragraph block id in the cross-link pass.
    span_to_blocks: dict[str, set[str]] = {}
    for span in getattr(qualified, "qualified_spans", []) or []:
        span_id = getattr(span, "span_id", None)
        block_id = getattr(span, "block_id", None)
        if span_id and block_id:
            span_to_blocks.setdefault(span_id, set()).add(block_id)

    evidence_block_index: dict[str, str] = {}
    for block_id, ev_ids in evidence_index.items():
        for ev_id in ev_ids:
            evidence_block_index.setdefault(ev_id, block_id)

    claim_link_index: dict[str, list[str]] = {}

    def _index_claim(key: str, claim_id: str) -> None:
        bucket = claim_link_index.setdefault(key, [])
        if claim_id not in bucket:
            bucket.append(claim_id)

    for claim in getattr(claim_objects, "claims", []) or []:
        claim_id = getattr(claim, "claim_id", None)
        if not claim_id:
            continue
        for ev_id in getattr(claim, "source_evidence_ids", []) or []:
            block_id = evidence_block_index.get(ev_id)
            if block_id:
                _index_claim(block_id, claim_id)
        for span_id in getattr(claim, "source_span_ids", []) or []:
            blocks = span_to_blocks.get(span_id)
            if blocks and len(blocks) == 1:
                _index_claim(next(iter(blocks)), claim_id)
            else:
                _index_claim(span_id, claim_id)

    return agent.run(
        structure,
        cartridge_id=cartridge_id,
        evidence_index=evidence_index,
        claim_link_index=claim_link_index,
        # IK-0571: 図表の teaching_takeaway（決定論のテンプレート文）の言語。未指定なら渡さない。
        **_language_kwargs_for(agent, language),
    )


def _empty_figure_table_result(document_id: str, cartridge_id: str | None):
    from episteme_graph.agents.figure_table_semantics.schema import (
        FigureTableSemanticsResult,
    )

    return FigureTableSemanticsResult(
        document_id=document_id,
        cartridge_id=cartridge_id,
        figures=[],
        tables=[],
        validation_issues=[],
    )


def _apparatus_daily_remaining(settings: Any) -> int:
    """画像パイプライン §10: vision 呼び出しの日次上限に対する残数を概算する。

    新テーブルは作らず、当日 (UTC) に開始した run の
    ``stage_outputs.apparatus_semantics.vision_calls`` を合算する方式（design doc
    §5-5 dev note）。クエリ失敗は非致命（上限を守る側に倒し、既定は「消費なし」
    として続行する。過大な vision コールを防ぎたいので、失敗時は保守的に上限を
    使い切ったとみなさず 0 に倒すのではなく、設定上限をそのまま返す。
    """
    limit = max(0, int(getattr(settings, "apparatus_max_calls_per_day", 30) or 0))
    try:
        from sqlalchemy import text as sa_text

        from core.postgres import get_session as _pg_session

        session = _pg_session()
        try:
            row = session.execute(
                sa_text(
                    """
                    SELECT COALESCE(SUM((stage_outputs#>>'{apparatus_semantics,vision_calls}')::int), 0)
                    FROM document_analysis_runs
                    WHERE started_at >= date_trunc('day', now())
                    """
                )
            ).fetchone()
            used = int(row[0] or 0) if row else 0
        finally:
            session.close()
    except Exception:
        logger.warning("apparatus_semantics: daily usage query failed (non-fatal)", exc_info=True)
        used = 0
    return max(0, limit - used)


def _build_apparatus_semantics(
    *,
    document_id: str,
    cartridge_id: str | None,
    fig_tbl: Any,
    structure: Any = None,
) -> tuple[Any, dict]:
    """apparatus_semantics ステージ本体（画像パイプライン §5-3/5-5）。

    document_figures（figure_image_extraction の成果）を読み、MinIO から画像
    bytes を取得し、ライブラリ retrieval（凍結版のみ、§6-5）で few-shot 候補を
    注入して ApparatusSemanticsAgent を実行する。上限（1 document あたり /
    日次）を超えた図は agent に渡さず ``skipped_by_limit`` として記録する (P4)。
    ``structure``（document_structure の成果）から ``collect_figure_context``
    で図ごとの周辺本文・略語辞書を収集し agent 入力に配線する（G1 ギャップ解消）。

    Returns: (ApparatusSemanticsResult, done_payload dict)
    """
    from core.config import get_settings
    from core.storage import get_storage_client
    from episteme_graph.agents.apparatus_semantics.agent import ApparatusSemanticsAgent
    from episteme_graph.agents.apparatus_semantics.schema import (
        FigureImageInput,
        IterativeConfig,
        LibraryCandidate,
    )

    from .figure_context import collect_figure_context
    from .figure_images import load_document_figures

    settings = get_settings()
    figure_rows = [
        row for row in load_document_figures(document_id)
        if row.get("status") == "extracted"
    ]

    storage = get_storage_client()

    # figure_table_semantics の FigureRecord を figure_key / caption_block_id で
    # 対応付ける（一致しなければ figure_record=None のまま渡す。§5-2）。
    fig_record_by_key: dict[str, dict] = {}
    fig_record_by_caption_block: dict[str, dict] = {}
    for fig in getattr(fig_tbl, "figures", []) or []:
        fig_dict = _to_plain_data(fig)
        fid = str(fig_dict.get("figure_id") or "")
        if fid:
            fig_record_by_key[fid] = fig_dict
        loc = fig_dict.get("source_location") or {}
        cbid = str(loc.get("caption_block_id") or "")
        if cbid:
            fig_record_by_caption_block[cbid] = fig_dict

    max_images = max(0, int(getattr(settings, "apparatus_max_images_per_document", 20) or 0))
    daily_remaining = _apparatus_daily_remaining(settings)

    # 反復照合パイプライン（#499）: iterative モードは engine が
    # hypothesis(非vision) → observation(vision) → alignment(非vision) →
    # verification(vision)×N という複数コールを1図に費やすため、事前フィルタも
    # 図あたり `1 + max_iterations` の保守的な見積りコストで許容図数を絞る
    # （daily_remaining >= 1 なら最低1図は許可し、0図に縮退させない）。
    analysis_mode = str(getattr(settings, "apparatus_analysis_mode", "iterative") or "iterative")
    iterative_enabled = analysis_mode != "one_shot"
    verify_max_iterations = max(0, int(getattr(settings, "apparatus_verify_max_iterations", 3) or 0))
    # ``model_name`` は audit-record 用のヒントで、実際の生成モデル解決は
    # llm_client 側（``ApparatusSemanticsLLMClient`` → ``core.llm.py`` の
    # ``resolve_scene_model``）が行う（schema.py の ``IterativeConfig.model_name``
    # docstring 参照）。ここで ``resolve_scene_model`` を直接呼ぶことで、
    # run override（``options.models["pipeline.vision"]`` 等。ランナーループが
    # 張る ``model_override`` contextvar 経由で反映される）を含めた実際の解決結果を
    # 監査記録に正しく反映する（旧実装は env 設定値の素読みで、run override は
    # 反映されず、env 未設定時は空文字のまま記録されていた）。
    iterative_config = IterativeConfig(
        enabled=iterative_enabled,
        max_iterations=verify_max_iterations,
        vision_call_budget=daily_remaining,
        model_name=resolve_scene_model("pipeline:apparatus_semantics").model,
    )
    if iterative_enabled:
        cost_per_figure = max(1, 1 + verify_max_iterations)
        allowed_by_budget = daily_remaining // cost_per_figure
        if allowed_by_budget <= 0 and daily_remaining >= 1:
            allowed_by_budget = 1
    else:
        allowed_by_budget = daily_remaining
    allowed_images = min(max_images, max(0, allowed_by_budget))

    figure_inputs: list[FigureImageInput] = []
    skipped_by_limit: list[str] = []
    context_collected = 0
    for idx, row in enumerate(figure_rows):
        figure_key = str(row.get("figure_key") or "")
        if idx >= allowed_images:
            skipped_by_limit.append(figure_key)
            continue

        image_bytes = None
        minio_key = row.get("minio_key")
        if minio_key:
            try:
                image_bytes = storage.get_object("figure-images", minio_key)
            except Exception:
                logger.warning(
                    "apparatus_semantics: failed to load figure image document=%s figure=%s",
                    document_id, figure_key, exc_info=True,
                )
                image_bytes = None

        fig_record = (
            fig_record_by_caption_block.get(str(row.get("caption_block_id") or ""))
            or fig_record_by_key.get(figure_key)
        )
        caption_text = str(row.get("caption_text") or "")
        inner_labels = row.get("inner_labels") or []

        try:
            fig_context = collect_figure_context(
                structure, row,
                inner_labels=inner_labels,
                max_items=settings.apparatus_context_max_items,
                max_chars=settings.apparatus_context_max_chars,
            )
        except Exception:
            logger.warning(
                "apparatus_semantics: figure context collection failed document=%s figure=%s",
                document_id, figure_key, exc_info=True,
            )
            fig_context = None
        if fig_context and fig_context.nearby_text:
            context_collected += 1

        figure_inputs.append(FigureImageInput(
            figure_id=str(row.get("id") or figure_key),
            figure_key=figure_key,
            figure_label=row.get("figure_label"),
            caption_text=caption_text,
            image_bytes=image_bytes,
            nearby_text=(fig_context.nearby_text if fig_context else []),
            figure_record=fig_record,
            inner_labels=inner_labels,
            abbreviations=(fig_context.abbreviations if fig_context else {}),
        ))

    # ライブラリ retrieval（凍結版のみ、§5-3/6-5）: cartridge が無ければ候補なしに
    # 縮退する（原則 5）。retrieval 失敗も非致命（search_frozen_entries は例外を
    # 投げず空リストを返す契約）。
    library_candidates: dict[str, list[LibraryCandidate]] = {}
    if cartridge_id:
        try:
            from core.library.search import search_frozen_entries
        except Exception:
            search_frozen_entries = None  # type: ignore[assignment]
        if search_frozen_entries is not None:
            for fig_input in figure_inputs:
                query_text = " ".join(
                    t for t in [
                        fig_input.caption_text,
                        *(fig_input.nearby_text or []),
                        *sorted((fig_input.abbreviations or {}).values()),
                    ] if t
                ).strip()
                if not query_text:
                    continue
                try:
                    hits = search_frozen_entries(
                        domain_key=cartridge_id,
                        query_text=query_text,
                        top_k=settings.apparatus_retrieval_top_k,
                    )
                except Exception:
                    logger.warning(
                        "apparatus_semantics: library retrieval failed document=%s figure=%s",
                        document_id, fig_input.figure_id, exc_info=True,
                    )
                    hits = []
                if hits:
                    library_candidates[fig_input.figure_id] = [
                        LibraryCandidate(
                            entry_id=str(h.get("entry_id") or ""),
                            version_no=int(h.get("version_no") or 0),
                            name=str(h.get("name") or ""),
                            aliases=list(h.get("aliases") or []),
                            summary=str(h.get("summary") or ""),
                            body=dict(h.get("body") or {}),
                        )
                        for h in hits
                    ]

    agent = ApparatusSemanticsAgent(cartridge_id=cartridge_id, iterative_config=iterative_config)
    result = agent.run(
        document_id=document_id,
        figures=figure_inputs,
        library_candidates=library_candidates,
        cartridge_id=cartridge_id,
    )

    # vision_calls は実測値: iterative_analysis を持つ record はその
    # vision_calls を合算し、持たない record（one_shot 経路 / iterative 無効）は
    # 従来どおり image_bytes 有無で1とみなす（設計書「コスト制御」節）。
    records = getattr(result, "apparatus_records", []) or []
    figure_input_by_id = {fi.figure_id: fi for fi in figure_inputs}
    _convergence_keys = (
        "converged", "max_iterations_reached", "no_progress",
        "aborted_error", "aborted_cost_limit",
    )
    convergence_counts = {key: 0 for key in _convergence_keys}
    vision_calls = 0
    for record in records:
        iterative = getattr(record, "iterative_analysis", None)
        if iterative is not None:
            vision_calls += int(getattr(iterative, "vision_calls", 0) or 0)
            status = getattr(iterative, "convergence_status", None)
            if status in convergence_counts:
                convergence_counts[status] += 1
        else:
            fig_input = figure_input_by_id.get(getattr(record, "figure_id", None))
            if fig_input is not None and fig_input.image_bytes:
                vision_calls += 1

    # #496: persist the generic vision classification/profile separately from
    # any teacher override.  Artifact persistence remains the source for old
    # runs; a DB write failure is therefore fail-soft and must not discard the
    # completed analysis result.
    try:
        from core.figure_presentation import persist_suggestions

        persist_suggestions(document_id, getattr(result, "apparatus_records", []) or [])
    except Exception:
        logger.warning(
            "apparatus_semantics: failed to persist figure presentation suggestions "
            "document=%s",
            document_id,
            exc_info=True,
        )

    seen_versions: set[tuple[str, int]] = set()
    referenced_versions: list[dict] = []
    for candidates in library_candidates.values():
        for c in candidates:
            key = (c.entry_id, c.version_no)
            if key in seen_versions:
                continue
            seen_versions.add(key)
            referenced_versions.append({"entry_id": c.entry_id, "version_no": c.version_no})

    done_payload = {
        "status": "completed",
        "apparatus_records": len(records),
        "vision_calls": vision_calls,
        "skipped_by_limit": skipped_by_limit,
        "referenced_library_versions": referenced_versions,
        "context_collected": context_collected,
        "presentation_modes": {
            mode: sum(
                1 for record in records
                if getattr(record, "suggested_mode", "unknown") == mode
            )
            for mode in (
                "functional_diagram", "data_plot", "descriptive_image", "mixed", "unknown"
            )
        },
        "iterative_mode": iterative_enabled,
    }
    if iterative_enabled:
        done_payload["convergence"] = convergence_counts
    # P0-10: 母集合 = 抽出済み（`status='extracted'`）の図、処理数 = agent に渡した図。
    # 上限で外した図は既存キー `skipped_by_limit`（図キーの列）に残っており、ここでは
    # 理由コードだけを共通形式で足す。1 document あたりの上限と日次 vision 予算は
    # どちらも「見ていない図」を生むので、効いた方を理由として並べる。
    coverage_reasons: list[str] = []
    if skipped_by_limit:
        if allowed_images >= max_images:
            coverage_reasons.append("skipped_by_limit")
        else:
            coverage_reasons.append("daily_call_limit_reached")
    _attach_coverage(
        done_payload,
        population=len(figure_rows),
        processed=len(figure_inputs),
        reasons=coverage_reasons,
        unit="figures",
    )
    return result, done_payload


def _ctxexpl_max_elements_per_document() -> int:
    try:
        return max(0, int(os.getenv("CTXEXPL_MAX_ELEMENTS_PER_DOCUMENT", "40")))
    except (TypeError, ValueError):
        return 40


def _ctxexpl_max_calls_per_day() -> int:
    try:
        return max(0, int(os.getenv("CTXEXPL_MAX_CALLS_PER_DAY", "20")))
    except (TypeError, ValueError):
        return 20


def _ctxexpl_model(effective_options: dict | None = None) -> str:
    """M層の正本（``core.llm_policy.resolve_scene_model``）でモデルを決める。

    ``ContextualExplanationAgent`` はモデル名を construction 時の明示引数
    (``llm_model=``) として受け取るため、``core.llm.py`` の呼び出し口で
    call-argument 扱いになり、M層設計書 §3 の解決順①（呼び出し側の明示引数）が
    最優先されてしまう。そのため、ランナーループが張る
    ``core.llm_policy.model_override`` の contextvar（解決順②）だけに任せられない。
    ``_discuss_opening_model`` と同じく **同じ正本関数**を呼んで解決してから渡す
    ことで、run override → user/system ポリシー →
    ``CTXEXPL_LLM_MODEL``（``llm_policy`` の ``_FEATURE_DIRECT_ENV``）→ fast tier
    の順が効く（M1: env をここで直読みしない）。

    ``effective_options["models"]`` の先読みは従来どおり維持する
    （``pipeline:contextual_explanation`` → ``pipeline`` の順）。ランナーループの
    ``model_override`` と同じ値になるが、この関数が override コンテキストの外から
    呼ばれても run 指定が効くようにしておく。
    """
    models = (effective_options or {}).get("models") if effective_options else None
    if isinstance(models, dict):
        override = models.get("pipeline:contextual_explanation") or models.get("pipeline")
        if isinstance(override, str) and override.strip():
            return override.strip()
    try:
        resolved = resolve_scene_model(f"{SCENE_PIPELINE}:contextual_explanation").model
    except Exception:
        logger.debug("failed to resolve contextual_explanation model", exc_info=True)
        resolved = ""
    if resolved:
        return resolved
    from core.config import get_settings

    return get_settings().llm_fast_model


def _build_contextual_explanation(
    *,
    document_id: str,
    cartridge_id: str | None,
    component_result: Any,
    claim_objects: Any,
    equations: Any,
    fig_tbl: Any,
    apparatus_result: Any,
    thesis: Any,
    material_id: str | None = None,
    derivations: Any = None,
    effective_options: dict | None = None,
) -> dict:
    """contextual_explanation ステージ本体（design doc §5.1）。

    入力構築は ``contextual_explanation_inputs.py`` に分離（Tier 3-19 方式）。
    ここでは (1) 優先順位付き・上限適用済みの要素リストを組み立て、
    (2) 日次コスト上限を CostGate で事前チェック（apparatus の
    ``_apparatus_daily_remaining`` と同じ「先に残数を見て、実行後に実測を計上する」
    流儀を、DB 集計クエリの代わりに再利用可能な CostGate プリミティブで行う。
    figure_reanalysis.py が既にこの組み合わせ方の前例）、(3) agent を実行し、
    (4) 結果を ``element_explanations`` に candidate として保存する。
    """
    from .contextual_explanation_inputs import build_contextual_explanation_inputs

    max_elements = _ctxexpl_max_elements_per_document()
    elements, meta = build_contextual_explanation_inputs(
        document_id=document_id,
        cartridge_id=cartridge_id,
        component_result=component_result,
        claim_objects=claim_objects,
        equations=equations,
        fig_tbl=fig_tbl,
        apparatus_result=apparatus_result,
        thesis=thesis,
        max_elements=max_elements,
        material_id=material_id,
        derivations=derivations,
    )

    payload: dict[str, Any] = {
        "status": "completed",
        "elements_considered": meta.get("considered", 0),
        "elements_selected": meta.get("selected", 0),
        "truncated": bool(meta.get("truncated", False)),
        "truncated_count": meta.get("truncated_count", 0),
        "counts_by_kind": meta.get("counts_by_kind", {}),
        "skipped": meta.get("skipped", []),
        # 指示書 §5.2: 教材提示対象の数式が何件あり、何件を入力化し、何件が
        # artifact 未解決だったか。CostGate 到達で生成を諦めた run でも残る。
        "required_equations_considered": meta.get("required_equations_considered", 0),
        "required_equations_selected": meta.get("required_equations_selected", 0),
        "required_equations_unresolved": meta.get("required_equations_unresolved", 0),
        "llm_calls": 0,
        "saved_candidates": 0,
        "agent_skipped": [],
    }

    # P0-10 の母集合: 入力化できた候補（considered）+ 入力化できずに skipped として
    # 記録した候補。処理数は「説明が1つ以上得られた要素」を後段で数える。
    ctxexpl_population = int(meta.get("considered") or 0) + len(meta.get("skipped") or [])

    def _ctxexpl_attach_coverage(explained: int) -> None:
        reasons: list[str] = []
        if int(payload.get("truncated_count") or 0) or payload.get("truncated"):
            reasons.append("max_elements")
        for entry in meta.get("skipped") or []:
            code = str((entry or {}).get("reason") or "").strip()
            if code:
                reasons.append(code)
        if payload.get("skipped_by_limit"):
            reasons.append("skipped_by_limit")
        if payload.get("agent_skipped"):
            reasons.append("agent_skipped")
        _attach_coverage(
            payload,
            population=ctxexpl_population,
            processed=explained,
            reasons=reasons,
            unit="elements",
        )

    if not elements:
        _ctxexpl_attach_coverage(0)
        return payload

    daily_limit = _ctxexpl_max_calls_per_day()
    daily_key = today_str()
    remaining = _ctxexpl_cost_gate.daily_remaining(daily_limit=daily_limit, daily_key=daily_key)
    if remaining <= 0:
        payload["skipped_by_limit"] = True
        logger.info(
            "contextual_explanation: daily call limit reached (limit=%d), skipping "
            "LLM generation for document=%s (%d element(s) considered)",
            daily_limit, document_id, len(elements),
        )
        _ctxexpl_attach_coverage(0)
        return payload

    from episteme_graph.agents.contextual_explanation.agent import ContextualExplanationAgent

    run_language = _run_generation_language(effective_options)
    if run_language:
        # 生成言語が run で指定されたときだけ渡す（未指定は従来どおり素材の言語に合わせる）。
        agent = ContextualExplanationAgent(
            llm_model=_ctxexpl_model(effective_options), language=run_language
        )
        payload["language"] = run_language
    else:
        agent = ContextualExplanationAgent(llm_model=_ctxexpl_model(effective_options))
    result = agent.run(elements, cartridge_id=cartridge_id)
    # Real usage is only known after the batched+repaired run completes (a
    # single stage run may cost more than 1 LLM call); book it post-hoc
    # against today's counter, exactly like figure_reanalysis.py's
    # vision-call accounting via CostGate.count_extra_daily.
    _ctxexpl_cost_gate.count_extra_daily(daily_key=daily_key, amount=result.llm_call_count)

    payload["llm_calls"] = result.llm_call_count
    payload["truncated"] = bool(payload["truncated"] or result.truncated)

    items: list[dict] = []
    agent_skipped: list[dict] = []
    explained_elements: set[tuple[str, str]] = set()
    for element_result in result.elements:
        if element_result.skipped_reason:
            agent_skipped.append({
                "element_type": element_result.element_type,
                "element_id": element_result.element_id,
                "reason": element_result.skipped_reason,
            })
            continue
        evidence = {
            "evidence_quote": element_result.evidence_quote,
            "reason": element_result.reason,
            "confidence": element_result.confidence,
        }
        if element_result.contextual_explanation or element_result.generic_explanation:
            # P0-10: 説明が1つでも得られた要素を「処理できた」と数える
            # （contextual / generic の2行は同じ要素の2面なので二重に数えない）。
            explained_elements.add(
                (str(element_result.element_type), str(element_result.element_id))
            )
        if element_result.contextual_explanation:
            items.append({
                "element_type": element_result.element_type,
                "element_id": element_result.element_id,
                "kind": "contextual",
                "body": element_result.contextual_explanation,
                "evidence": dict(evidence),
                "created_by": "pipeline",
            })
        if element_result.generic_explanation:
            items.append({
                "element_type": element_result.element_type,
                "element_id": element_result.element_id,
                "kind": "generic",
                "body": element_result.generic_explanation,
                "evidence": dict(evidence),
                "created_by": "pipeline",
            })
    payload["agent_skipped"] = agent_skipped
    _ctxexpl_attach_coverage(len(explained_elements))

    if items:
        from core.postgres import get_session as _pg_session

        session = _pg_session()
        try:
            from core.element_explanations import insert_candidates

            saved = insert_candidates(session, document_id, items)
            session.commit()
            payload["saved_candidates"] = len(saved)
        except Exception:
            session.rollback()
            logger.warning(
                "contextual_explanation: failed to persist candidate explanations "
                "(non-fatal): document=%s",
                document_id, exc_info=True,
            )
        finally:
            session.close()

    return payload


def _discuss_opening_max_items_per_document() -> int:
    try:
        return max(0, int(os.getenv("DISCUSS_OPENING_MAX_ITEMS_PER_DOCUMENT", "4")))
    except (TypeError, ValueError):
        return 4


def _discuss_opening_max_calls_per_day() -> int:
    try:
        return max(0, int(os.getenv("DISCUSS_OPENING_MAX_CALLS_PER_DAY", "20")))
    except (TypeError, ValueError):
        return 20


#: 解析 run の生成言語（``document_analysis_runs.options.language``）の語彙。
RUN_GENERATION_LANGUAGES = ("ja", "en")


def _run_generation_language(effective_options: dict | None) -> str | None:
    """run options の ``language``（``ja`` / ``en``）。語彙外・未指定は ``None``。

    教員がアップロード / URL 取得 / 再解析で選んだ生成物の言語。``None`` のときは
    各ステージの従来の既定（discuss_opening = env、contextual_explanation = 素材の言語）。
    """
    raw = (effective_options or {}).get("language")
    text = str(raw or "").strip().lower()
    return text if text in RUN_GENERATION_LANGUAGES else None


def _run_language(ctx: "PipelineContext") -> str | None:
    """この run の生成言語（``ja`` / ``en`` / ``None``）を読む唯一の入口（IK-0571）。

    run options の ``language`` を語彙で絞った値。discuss_opening / contextual_explanation /
    paper_skeleton / thesis_reconstruction / component_assembly / narrative_annotator /
    figure_table_semantics（決定論テンプレートの言語）が使う。
    """
    return _run_generation_language(getattr(ctx, "effective_options", None))


def _language_run_kwargs(agent: Any, ctx: "PipelineContext") -> dict[str, Any]:
    """agent.run() に渡す ``language`` kwarg（指定があり、run が受け取れるときだけ）。

    **未指定なら空 dict** — 呼び出しは従来と 1 文字も変わらない（A層の既定の挙動を変えない）。
    差し替えられたテスト用 agent が ``language`` を受けないときも渡さない
    （apparatus_semantics と同じ防御的な渡し方）。
    """
    return _language_kwargs_for(agent, _run_language(ctx))


def _language_kwargs_for(agent: Any, language: str | None) -> dict[str, Any]:
    """``_language_run_kwargs`` の本体（ctx を持たない builder からも使う）。"""
    if not language:
        return {}
    try:
        params = inspect.signature(agent.run).parameters
    except (TypeError, ValueError, AttributeError):
        return {}
    accepts = "language" in params or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    )
    return {"language": language} if accepts else {}


def _discuss_opening_language(run_language: str | None = None) -> str:
    """生成言語（設計書 §4.1 / §14）。``lecture_language`` は使わない — 同じ論文が言語設定の
    違うコースに載りうるため、document 単位の生成物は run options → env の順で決める。"""
    if run_language in RUN_GENERATION_LANGUAGES:
        return str(run_language)
    return (os.getenv("DISCUSS_OPENING_LANGUAGE", "") or "ja").strip() or "ja"


def _discuss_opening_model() -> str:
    """M層の正本（``core.llm_policy.resolve_scene_model``）でモデルを決める。

    ``DiscussOpeningAgent`` はモデル名を construction 引数で受けるため、ランナー
    ループが張る ``model_override`` の contextvar（解決順②）を素通ししてしまう。
    ここで **同じ正本関数**を呼んで解決してから渡すことで、run override →
    user/system ポリシー → ``DISCUSS_OPENING_LLM_MODEL``（``llm_policy`` の
    ``_FEATURE_DIRECT_ENV``）→ fast tier の順が効く。この関数は本ステージが
    ``model_override`` コンテキストの内側で実行されることを前提にしている
    （``run_document_pipeline`` のループがステージ単位で張る）。
    """
    try:
        return resolve_scene_model(f"{SCENE_PIPELINE}:discuss_opening").model
    except Exception:
        logger.debug("failed to resolve discuss_opening model", exc_info=True)
        return ""


def _build_discuss_opening(
    *,
    document_id: str,
    cartridge_id: str | None,
    artifacts: dict,
    derivations: Any,
    equations: Any,
    language: str | None = None,
) -> dict:
    """discuss_opening ステージ本体（``discuss_opening_authoring_design.md`` §4.1）。

    (1) 素材（D層の未検証前提 / derivation の operation 列 / thesis の合成文）を
    ``core.discuss.authoring`` で**解決済みテキスト**として組み立て、
    (2) 日次コスト上限を CostGate で事前チェックし（contextual_explanation と同じ
    「先に残数を見て、実行後に実測を計上する」流儀）、
    (3) agent を 1 document = 1 コールで実行し、
    (4) 結果を ``element_explanations`` に ``element_type='document'`` /
    ``kind='contextual'`` / ``role='discussion_seed'`` の candidate として保存する
    （再解析時、同じキーの既存 candidate は superseded・approved は不変）。

    素材が無い document は**生成しない**（``skipped_reason='no_source_material'`` を
    stage_outputs に正直に記録する。根拠の無い火種を創作させない — 設計書 §4.1）。

    未検証前提の出所は2系統ある（``assumption_source`` に記録する）:

    - ``"ledger"``: D層 ``epistemic_ledger``（再解析時。前 run の行がまだ残っている）
    - ``"artifact_fallback"``: 台帳が空のとき（初回解析）に in-run artifact から
      同じ保守的マッピングで導出したもの（[D-4]。台帳への記帳はしない）
    """
    from core.discuss.authoring import (
        build_discuss_opening_input,
        collect_untested_assumptions,
        compute_source_fingerprint,
        derive_untested_assumptions_from_artifacts,
    )

    max_items = _discuss_opening_max_items_per_document()
    language = _discuss_opening_language(language)

    payload: dict[str, Any] = {
        "status": "completed",
        "language": language,
        "max_items": max_items,
        "assumption_count": 0,
        "author_choice_count": 0,
        "llm_calls": 0,
        "seed_count": 0,
        "saved_candidates": 0,
        "truncated": False,
        "truncated_count": 0,
    }

    untested_assumptions: list[dict] = []
    session = None
    ledger_stats: dict = {}
    try:
        from core.postgres import get_session as _pg_session

        session = _pg_session()
        untested_assumptions = collect_untested_assumptions(
            session, document_id, stats=ledger_stats
        )
    except Exception:
        # 台帳未整備 / DB 不達でもステージは進める（operation だけで生成できる）。
        payload["assumption_lookup_failed"] = True
        logger.warning(
            "discuss_opening: failed to read epistemic_ledger (non-fatal): document=%s",
            document_id, exc_info=True,
        )
    finally:
        if session is not None:
            session.close()

    if untested_assumptions:
        payload["assumption_source"] = "ledger"
    if int(ledger_stats.get("opaque_skipped") or 0):
        # [D-1] 不透明 ID だけの台帳行は素材にしない（落とした件数は正直に残す, P4）。
        payload["assumption_rows_skipped_opaque"] = int(ledger_stats["opaque_skipped"])

    if not untested_assumptions:
        # [D-4] 台帳は pipeline **完了後**の backfill が書くため、初回解析では構造的に
        # 空になる。台帳と同じ保守的マッピングを in-run artifact に写像して素材を作る
        # （D層への記帳はしない）。
        fallback_stats: dict = {}
        try:
            untested_assumptions = derive_untested_assumptions_from_artifacts(
                artifacts, stats=fallback_stats
            )
        except Exception:
            logger.warning(
                "discuss_opening: artifact fallback for untested assumptions failed "
                "(non-fatal): document=%s",
                document_id, exc_info=True,
            )
            untested_assumptions = []
        if untested_assumptions:
            payload["assumption_source"] = "artifact_fallback"
        if int(fallback_stats.get("opaque_skipped") or 0):
            payload["assumption_rows_skipped_opaque"] = int(
                payload.get("assumption_rows_skipped_opaque") or 0
            ) + int(fallback_stats["opaque_skipped"])

    agent_input = build_discuss_opening_input(
        document_id=document_id,
        artifacts=artifacts,
        derivations=derivations,
        equations=equations,
        untested_assumptions=untested_assumptions,
        language=language,
        max_seeds=max_items,
    )
    payload["assumption_count"] = len(agent_input.get("untested_assumptions") or [])
    payload["author_choice_count"] = len(agent_input.get("author_choices") or [])

    # P0-10: このステージは 1 document = 1 コールで素材全体を見るので、母集合 =
    # 組み立てた素材（未検証前提 + 著者の選択）、処理数 = 実際に LLM へ渡せたか
    # （0 か全部）。素材ゼロは「取りこぼし」ではなく素材が無いという事実なので
    # population=0 / truncated=0 のまま正直に残る。種（seed）の上限による
    # 打ち切りは出力側の話で、既存キー ``truncated_count`` がそのまま持つ。
    discuss_population = int(payload["assumption_count"]) + int(payload["author_choice_count"])

    def _discuss_attach_coverage(processed: int, reasons: list[str] | None = None) -> None:
        _attach_coverage(
            payload,
            population=discuss_population,
            processed=processed,
            reasons=reasons,
            unit="source_items",
        )

    if max_items <= 0:
        payload["skipped_reason"] = "item_limit_is_zero"
        _discuss_attach_coverage(0, ["item_limit_is_zero"])
        return payload

    if not (payload["assumption_count"] or payload["author_choice_count"]):
        payload["skipped_reason"] = "no_source_material"
        logger.info(
            "discuss_opening: no untested assumption / author choice for document=%s; "
            "skipping generation",
            document_id,
        )
        _discuss_attach_coverage(0, ["no_source_material"])
        return payload

    daily_limit = _discuss_opening_max_calls_per_day()
    daily_key = today_str()
    remaining = _discuss_opening_cost_gate.daily_remaining(
        daily_limit=daily_limit, daily_key=daily_key
    )
    if remaining <= 0:
        payload["skipped_by_limit"] = True
        payload["skipped_reason"] = "daily_call_limit_reached"
        logger.info(
            "discuss_opening: daily call limit reached (limit=%d), skipping generation "
            "for document=%s",
            daily_limit, document_id,
        )
        _discuss_attach_coverage(0, ["daily_call_limit_reached"])
        return payload

    from episteme_graph.agents.discuss_opening.agent import DiscussOpeningAgent

    agent = DiscussOpeningAgent(llm_model=_discuss_opening_model() or None)
    result = agent.run(agent_input, cartridge_id=cartridge_id)
    # 実測の事後計上（contextual_explanation / figure_reanalysis と同じ会計）。
    _discuss_opening_cost_gate.count_extra_daily(
        daily_key=daily_key, amount=result.llm_call_count
    )

    payload["llm_calls"] = result.llm_call_count
    payload["seed_count"] = len(result.seeds)
    payload["truncated"] = bool(result.truncated)
    payload["truncated_count"] = int(result.truncated_count or 0)
    if result.skipped_reason:
        payload["skipped_reason"] = result.skipped_reason
    if result.review_notes:
        payload["review_notes"] = list(result.review_notes)

    # LLM が素材全体を1コールで見た run は processed = 母集合。agent 自身が
    # 生成を見送った（``skipped_reason``）run は素材を活かせなかったので 0 に倒す。
    if result.skipped_reason and not payload["llm_calls"]:
        _discuss_attach_coverage(0, [str(result.skipped_reason)])
    else:
        _discuss_attach_coverage(discuss_population)

    if not result.seeds:
        return payload

    fingerprint = compute_source_fingerprint(artifacts)
    payload["source_fingerprint"] = fingerprint

    from core.element_explanations import (
        ELEMENT_TYPE_DOCUMENT,
        KIND_CONTEXTUAL,
        PIPELINE_CREATED_BY,
        ROLE_DISCUSSION_SEED,
    )

    items = [
        {
            "element_type": ELEMENT_TYPE_DOCUMENT,
            "element_id": str(document_id),
            "kind": KIND_CONTEXTUAL,
            "role": ROLE_DISCUSSION_SEED,
            "body": seed.body,
            "evidence": {
                "evidence_quote": seed.evidence_quote,
                "reason": seed.reason,
                "confidence": seed.confidence,
                "grounded_in": seed.grounded_in,
                "language": result.language,
                "source_fingerprint": fingerprint,
                "opening_version": result.opening_version,
            },
            "created_by": PIPELINE_CREATED_BY,
        }
        for seed in result.seeds
    ]

    from core.postgres import get_session as _pg_session

    session = _pg_session()
    try:
        from core.element_explanations import insert_candidates

        saved = insert_candidates(session, document_id, items)
        session.commit()
        payload["saved_candidates"] = len(saved)
    except Exception:
        session.rollback()
        logger.warning(
            "discuss_opening: failed to persist candidate seeds (non-fatal): document=%s",
            document_id, exc_info=True,
        )
    finally:
        session.close()

    return payload


def _build_landscape_placement(ctx: PipelineContext) -> dict:
    """landscape_placement ステージ本体（``knowledge_landscape_design.md`` §7.1）。

    実体は ``core.landscape.builder.build_and_store_placements`` への薄い委譲で、
    admin の手動再提案（``.../placements/propose``）と**同一コードパス・同一日次
    予算**を通る（§7.1）。コスト上限・モデル解決（M層）・骨格列挙・永続化はすべて
    builder 側に置き、ここでは in-run artifact を渡すだけにする（未指定なら builder が
    ``core.deliberation.refs.document_run_artifacts`` で DB から読む）。
    """
    from core.landscape.builder import build_and_store_placements

    payload = build_and_store_placements(
        document_id=ctx.document_id,
        artifacts=ctx.all_artifacts(),
        run_id=ctx.run_id,
    )
    if isinstance(payload, dict):
        # P0-10: 母集合 = 照合した凍結骨格ドメイン（``domains_checked``）、処理数 =
        # そのうち配置が付いたドメイン。配置できなかったドメインは既存キー
        # ``unplaced_domains`` が理由付きで持っており（LS: 配置不能は失敗でなく信号）、
        # ここでは共通形式の3値と理由コードだけを additive に足す。生成前に降りた run
        # （骨格なし / 素材なし / 日次上限 / 上限0）は processed=0 + その理由コード。
        domains_checked = [str(d) for d in (payload.get("domains_checked") or [])]
        unplaced = payload.get("unplaced_domains") or []
        unplaced_keys = [
            str((u or {}).get("domain_key") or "")
            for u in unplaced
            if isinstance(u, dict) and (u or {}).get("domain_key")
        ]
        skipped_reason = str(payload.get("skipped_reason") or "").strip()
        reasons: list[str] = []
        details: dict[str, Any] = {}
        if skipped_reason and not payload.get("llm_calls"):
            processed = 0
            reasons.append(skipped_reason)
        else:
            processed = max(len(domains_checked) - len(unplaced_keys), 0)
            if unplaced_keys:
                reasons.append("unplaced_domain")
                details["unplaced_domain_keys"] = unplaced_keys
            if payload.get("truncated"):
                reasons.append("max_placements")
            if skipped_reason:
                reasons.append(skipped_reason)
        _attach_coverage(
            payload,
            population=len(domains_checked),
            processed=processed,
            reasons=reasons,
            unit="domains",
            details=details or None,
        )
    return payload


def _build_course_mapping(
    *,
    agent_classes: dict,
    document_id: str,
    cartridge_id: str | None,
    component_result: Any,
    claim_objects: Any,
):
    from episteme_graph.agents.course_mapping.agent import CourseMappingAgent

    agent = _resolve_agent_factory(
        agent_classes, "CourseMappingAgent", CourseMappingAgent
    )
    components = list(getattr(component_result, "components", []) or [])
    claims = list(getattr(claim_objects, "claims", []) or [])
    return agent.run(
        document_id=document_id,
        components=components,
        claims=claims,
        cartridge_id=cartridge_id,
    )


def _empty_course_mapping_result(document_id: str, cartridge_id: str | None):
    from episteme_graph.agents.course_mapping.schema import CourseMappingResult

    return CourseMappingResult(
        document_id=document_id,
        cartridge_id=cartridge_id,
        topics=[],
        validation_issues=[],
    )


def _build_blueprint(
    *,
    agent_classes: dict,
    course_mapping: Any,
    component_result: Any,
    course_id: str | None,
):
    from episteme_graph.agents.blueprint.agent import BlueprintAgent

    agent = _resolve_agent_factory(agent_classes, "BlueprintAgent", BlueprintAgent)
    return agent.run(
        course_mapping,
        component_result,
        course_id=course_id,
    )


def _empty_blueprint_result(document_id: str, course_id: str | None):
    from episteme_graph.agents.blueprint.schema import BlueprintResult

    return BlueprintResult(
        blueprint_id=f"blueprint_{document_id}",
        document_id=document_id,
        source_course_id=course_id or document_id,
        audience_level="graduate_seminar",
        narrative_arc=[],
        review_notes=[],
        validation_issues=[],
    )


# GROBID は同時要求がプールを超えると 503 を返す（砂場の一括投入で 4 本中 3 本が fallback になった原因の
# 有力候補）。接続失敗・5xx は短い間隔で数回だけやり直し、理由を artifact に残す。
GROBID_RETRY_DELAYS_S: tuple[float, ...] = (5.0, 20.0)


def _grobid_failure_reason(exc: BaseException) -> str:
    text = str(exc).strip().replace("\n", " ")
    return f"{type(exc).__name__}: {text[:200]}" if text else type(exc).__name__


def _grobid_retryable(exc: BaseException) -> bool:
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int):
        return status in (429, 502, 503, 504)
    # requests 系の接続失敗・タイムアウトだけを対象にする（組み込み ConnectionError 等は即縮退）
    module = type(exc).__module__ or ""
    return module.startswith("requests") and type(exc).__name__ in (
        "ConnectionError", "Timeout", "ReadTimeout", "ConnectTimeout")


def _grobid_parse_with_retry(pdf_bytes: bytes, document_id: str, *, sleep=None) -> tuple[str | None, str | None, int]:
    """GROBID を呼び、(tei_xml, fallback_reason, attempts) を返す。失敗は非致命（PyMuPDF 経路へ）。"""
    import time as _time

    _sleep = sleep or _time.sleep
    reason: str | None = None
    attempts = 0
    for i in range(len(GROBID_RETRY_DELAYS_S) + 1):
        attempts = i + 1
        try:
            tei = _run_grobid_parse(pdf_bytes)
            if tei:
                return tei, None, attempts
            reason = "empty_response"
        except Exception as exc:  # noqa: BLE001 — 理由を artifact に残して縮退する
            reason = _grobid_failure_reason(exc)
            if not _grobid_retryable(exc):
                break
        if i < len(GROBID_RETRY_DELAYS_S):
            _sleep(GROBID_RETRY_DELAYS_S[i])
    logger.warning(
        "grobid_parse failed (non-fatal); will use PyMuPDF fallback: document=%s reason=%s attempts=%d",
        document_id, reason, attempts,
    )
    return None, reason, attempts


def _run_grobid_parse(pdf_bytes: bytes) -> str | None:
    """PDF bytes を GROBID に送信して TEI XML を返す。失敗時は None を返す。"""
    from core.extractor import extract_tei_xml_from_pdf_bytes
    return extract_tei_xml_from_pdf_bytes(pdf_bytes)


def _agent_input_count(
    stage: str,
    agent_classes: dict,
    structure: Any,
    skeleton: Any,
    cartridge_id: str | None,
    *,
    roles: Any | None = None,
) -> int:
    try:
        if stage == "rhetorical_role":
            agent = _instantiate(agent_classes["RhetoricalRoleAgent"])
            cartridge = agent._load_cartridge(cartridge_id)
            return len(agent._input_builder.build(structure, skeleton, cartridge=cartridge))
        if stage == "claim_qualification":
            agent = _instantiate(agent_classes["ClaimQualificationAgent"])
            cartridge = agent._load_cartridge(cartridge_id)
            return len(agent._input_builder.build(structure, skeleton, roles, cartridge=cartridge))
        if stage == "equation_semantics":
            agent = _instantiate(agent_classes["EquationSemanticsAgent"])
            cartridge = agent._load_cartridge(cartridge_id)
            return len(agent._input_builder.build(structure, skeleton=skeleton, roles=roles, cartridge=cartridge))
    except Exception:
        logger.warning("Failed to estimate %s input count", stage, exc_info=True)
    return 0
