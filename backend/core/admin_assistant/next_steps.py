"""Next Steps エンジン（G層 — 状態から導出する To-Do）。

正本: docs/features/guidance_layer_design.md §3。

設計原則:
  - G1 完了フラグを持たない: サーバ状態（教材・解析 run・コース・binding・公開状態）から
    毎回決定論的に導出する。タスクを実施すれば項目は自動消滅する。
  - G2 非LLM・同期: ルールベースの投影のみ（LLM を呼ばない、P6 と同型）。
  - G3 Capability Registry を単一の真実源として再利用する: 各ルールは登録済みの
    capability を参照し、現在ロールで到達不能なルールは**評価すらしない**（fail-closed）。
  - G5 却下は保持: dismiss は `assistant_step_dismissals` に revoked=FALSE の行として
    永続化し、restore は revoked=TRUE への状態遷移（行削除しない, P4 と同型）。
  - G6 理由は事実文で: `reason` は根拠付きの事実文のみ。煽り文句・督促・数値の煽動はしない。
  - G7 既存層（A/B/C/D/R/V）の core コードは読むだけ。ここで行う書き込みは
    `assistant_step_dismissals` の upsert / revoked 更新のみ（監査記録は呼び出し側の
    routes が theory_review_events に対して行う）。

このモジュールは **FastAPI / LLM クライアント（openai 等）を import しない**（G2/G7）。
SQLAlchemy セッション（`core.postgres.get_session()` が返す Session 相当のオブジェクト）を
受け取って読み取り専用の投影を行うだけで、DDL やスキーマ変更は行わない。
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import text as sa_text

from core import analysis_degradation
from core import atlas_store
from core import coverage_facts
from core import document_refs as _document_refs
from core import element_explanations as element_explanations_store
from core import privacy
from core import role_policy as _role_policy
from core.admin_assistant import capabilities as caps
from core.admin_assistant import knowledge as admin_kb
from core.course_data import course_atlas_binding_facts
from core.course_data import (
    course_atlas_binding_pending,
    course_cartridge_id,
    course_source_material_ids,
    iter_all_topics,
)
from core.help_kb import manual as help_manual
from core.status import projector as status_projector
from core.status import schema as status_schema

# ---------------------------------------------------------------------------
# ルールカタログ v1（設計 §3.1）
# ---------------------------------------------------------------------------

RULE_MATERIALS_NONE = "materials.none"
RULE_MATERIAL_ANALYSIS_FAILED = "material.analysis_failed"
RULE_MATERIAL_NO_COURSE = "material.no_course"
RULE_COURSE_NOT_PUBLISHED = "course.not_published"
RULE_COURSE_NO_ATLAS_BINDING = "course.no_atlas_binding"
# atlas_binding_lifecycle_design.md §5: コース起点で新分野を仮予約した後、骨格が
# 凍結されて割り当てを完了できる状態 / バインド済み node_id が現行凍結版に無い状態。
RULE_COURSE_ATLAS_BINDING_READY = "course.atlas_binding_ready"
RULE_COURSE_ATLAS_BINDING_STALE = "course.atlas_binding_stale"
RULE_COURSE_AUDIO_MISSING = "course.audio_missing"
# N13（#496 追随）: 本人所有の教材に未レビューの AI 図分類が残っている。
# `material.inventory_unvisited` は「見たかどうか」の押し付けになるため意図的に
# 実装しない（vision_ux_gap_survey_2026-07-17.md §5-5 の見送り推奨, G4）。
RULE_FIGURE_UNREVIEWED_MODES = "figure.unreviewed_modes"

# 計器の空振り是正（2026-09-19 実測）: 解析は「completed」で終わっているのに、
# 上流が黙って欠けている 2 つの状態を教員に見せる。どちらも参照の健全性
# （core/reference_health.py）では ok と読める（参照は解決しているため）。
#   - material.explanations_skipped: 要素の二層説明が日次上限で 1 件も生成されなかった
#     （実測 8/11 本。stage_outputs に skipped_by_limit が残るだけで誰にも見えない）。
#   - material.ingest_incomplete: 取り込みの完全性チェックが complete=false
#     （実測 11/12 本。document_completeness artifact 止まりで画面に出ない）。
RULE_MATERIAL_EXPLANATIONS_SKIPPED = "material.explanations_skipped"
RULE_MATERIAL_INGEST_INCOMPLETE = "material.ingest_incomplete"

# IK-0362（2026-09-27 ペルソナ通し受講）: 解析の途中で AI 提供元の呼び出しが失敗した
# （課金残高切れ・利用上限など）のに、各ステージが縮退として吸収して run は completed に
# なる。採用 run の ``stage_outputs.llm_failures``（orchestrator が完了時に U層の失敗行から
# 書く事実ブロック）があれば、成果の一部が欠けている可能性を事実文で伝え、再実行へ道案内する。
RULE_MATERIAL_ANALYSIS_LLM_FAILED = "material.analysis_llm_failed"

# IK-0363（2026-09-27 ペルソナ通し受講）: 本人所有の教材がゼロでも、公開・グループ共有された
# 教材からコースを作れる。そのとき「登録されている教材がまだありません」とだけ案内すると
# 次の一歩（コース作成）を隠すので、所有ゼロ・利用可能ありの状態を別ルールで案内する。
RULE_MATERIALS_SHARED_AVAILABLE = "materials.shared_available"

# discuss_opening_authoring_design.md §6.2: 生成は document 単位だが、添削の動機は
# コースを作るときに生まれる。所有コースのソース論文に未確認の「議論のきっかけ」
# （element_explanations の element_type='document' / role='discussion_seed'）が残っている。
RULE_COURSE_DISCUSS_OPENING_UNREVIEWED = "course.discuss_opening_unreviewed"

# 是正 F4（六つのレンズ レンズ6 提案6、2026-09-10）: コースの topics[].prerequisites に
# 書かれた前提知識のうち、コース内のトピックにも、コースのソース資料の本文にも対応が
# 見つからないものがある。学習者側は3段解決の③（model_generated + 閉世界の事実文）へ
# 落ちるので、教員には「資料が無い」事実だけを道案内で伝える（督促しない, G4/G6）。
RULE_COURSE_PREREQUISITE_UNCOVERED = "course.prerequisite_uncovered"

# 学ぶ単位の一級化 P2-5（learning_units_design.md §7・オーナー判断 O-5）: 公開済みの
# コースが束ねている論理要素・主張に、教員が承認した（`teacher_approved`）ものが1件も
# 無い。freeze は承認を経由しないため「承認0のまま配信」が構造上起こりうる（C-6）。
# **配信は止めず**（LU8 / RR7）、事実だけを教員に見せる（学習者へは何も変えない）。
RULE_COURSE_DELIVERED_UNREVIEWED = "course.delivered_unreviewed"

# 第 25 周 面 D 第 2 周（IK-0872 / IK-0880 の残り）: 所有コースのトピックに、保存済みの
# 決定論付録（「この節で使う数式」「この節で参照する図」）がいまの根拠から作る形と違うものが
# ある。保存済みの付録は読み時に付け直さない（スライド境界・音声の番号が黙って動くため）ので、
# 教員に事実を見せて原稿スタジオの [付録を付け直す] へ道案内だけする（代行しない）。
RULE_COURSE_TOPIC_APPENDIX_STALE = "course.topic_appendix_stale"

# 手法のカード Phase 4（method_cards_design.md §9.1・MC-O2）: 受講者の「まだ分からない」の
# k-匿名集約（カード × 版）に出たカードがあり、その版以降に凍結が無い。新しい版を凍結すれば
# 消える（完了フラグを持たない = G1）。集約の正本は core/method_cards/unclear.py（同じ関数を読む）。
RULE_METHOD_CARD_UNCLEAR_PENDING = "method_card.unclear_pending"

# 利用者マニュアル KB（help_kb, manual_help_kb_design.md §4-1）: 需要側 + 供給側の
# 両面計器。改善ループを閉じるための3ルール（2026-07-25 追加）。
RULE_MANUAL_HELP_GAPS_PENDING = "manual.help_gaps_pending"     # 需要側: help_usage 無ヒット/未整備の k-匿名集計
RULE_ASSISTANT_KB_UNDOCUMENTED = "assistant_kb.undocumented"   # 供給側: capability の操作KB未整備
RULE_MANUAL_TODO_UNRESOLVED = "manual.todo_unresolved"         # TODO 可視化: 索引除外チャンク

SEVERITY_REQUIRED = "required"
SEVERITY_RECOMMENDED = "recommended"
SEVERITY_OPTIONAL = "optional"
SEVERITIES = (SEVERITY_REQUIRED, SEVERITY_RECOMMENDED, SEVERITY_OPTIONAL)
_SEVERITY_RANK = {SEVERITY_REQUIRED: 0, SEVERITY_RECOMMENDED: 1, SEVERITY_OPTIONAL: 2}

# rule_id -> {"severity": ..., "capability_id": ...}
# G3 fail-closed 判定（capabilities_for(role) 経由）とガードレールテストの両方が参照する。
RULE_CATALOG: dict[str, dict[str, str]] = {
    RULE_MATERIALS_NONE: {
        "severity": SEVERITY_REQUIRED,
        "capability_id": "materials.upload",
    },
    # IK-0363: 所有ゼロでも共有教材でコースを作れる。道案内はコース構築（material.no_course と同じ）。
    RULE_MATERIALS_SHARED_AVAILABLE: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "course_builder.open",
    },
    RULE_MATERIAL_ANALYSIS_FAILED: {
        "severity": SEVERITY_REQUIRED,
        "capability_id": "materials.upload",  # v1 は道案内のみ（設計 §3.1）
    },
    RULE_MATERIAL_NO_COURSE: {
        "severity": SEVERITY_REQUIRED,
        "capability_id": "course_builder.open",
    },
    RULE_COURSE_NOT_PUBLISHED: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "course.publish",
    },
    RULE_COURSE_NO_ATLAS_BINDING: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "course.atlas_binding",
    },
    RULE_COURSE_ATLAS_BINDING_READY: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "course.atlas_binding",  # 既存 capability を再利用（G3: registry 変更不要）
    },
    RULE_COURSE_ATLAS_BINDING_STALE: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "course.atlas_binding",
    },
    RULE_COURSE_AUDIO_MISSING: {
        "severity": SEVERITY_OPTIONAL,
        "capability_id": "lecture_studio.generate_audio",
    },
    RULE_FIGURE_UNREVIEWED_MODES: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "materials.review_figures",  # 道案内のみ（図モーダルへ, #496）
    },
    # 2026-09-19: どちらも解消手段は「その教材の行でパイプラインを実行し直す」。
    # 専用 capability は作らず、教材行そのものへ案内する既存 capability を再利用する
    # （G3: registry を単一の真実源に保ち、道案内の粒度で新規登録を増やさない）。
    # 解消手段は行の「パイプラインを実行 ▼」（要素の説明だけなら個別ステージ）。第 2 波で
    # 専用 capability materials.rerun_pipeline（道案内のみ）を足した（2026-09-19）。
    RULE_MATERIAL_EXPLANATIONS_SKIPPED: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "materials.rerun_pipeline",  # 道案内のみ
    },
    RULE_MATERIAL_INGEST_INCOMPLETE: {
        # optional: PDF 経路はページ被覆の理由でほぼ全教材が complete=false になるため、
        # recommended にすると上限 10 件の一覧を埋め尽くして他の To-Do を押し出す
        # （2026-09-19 再現性レビュー §7）。事実は計器（reference_health の facts）にも出る。
        "severity": SEVERITY_OPTIONAL,
        "capability_id": "materials.rerun_pipeline",  # 道案内のみ（全実行 / PDF再登録）
    },
    # IK-0362: 解消手段は同じく「パイプラインを実行し直す」。既存 capability を再利用する（G3）。
    RULE_MATERIAL_ANALYSIS_LLM_FAILED: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "materials.rerun_pipeline",  # 道案内のみ
    },
    RULE_COURSE_DISCUSS_OPENING_UNREVIEWED: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "course.discuss_opening_review",  # 道案内のみ（説明レビューキューへ）
    },
    # 是正 F4: 解消手段は「その前提を扱う資料を足す」なので既存 capability
    # （教材アップロードへの道案内）を再利用する。新 capability を作らない（G3）。
    RULE_COURSE_PREREQUISITE_UNCOVERED: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "materials.upload",  # 道案内のみ
    },
    # P2-5: 解消手段はグラフ対話レビュー画面での承認・却下なので既存 capability を
    # 再利用する（新 capability を作らない, G3）。
    RULE_COURSE_DELIVERED_UNREVIEWED: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "materials.graph_review",  # 道案内のみ
    },
    # 道案内は原稿スタジオのコース選択まで（以降の手順は理由の文が言う）。既存の
    # guidance_only capability を再利用し、新規登録しない（G3）。
    RULE_COURSE_TOPIC_APPENDIX_STALE: {
        "severity": SEVERITY_OPTIONAL,
        "capability_id": "lecture_studio.generate_audio",  # 道案内のみ（最初の 1 段だけ使う）
    },
    # 手法のカード Phase 4: 解消手段はナレッジライブラリでカードの下書きを直して凍結すること。
    # 既存の guidance_only capability を再利用する（新 capability を作らない, G3）。
    RULE_METHOD_CARD_UNCLEAR_PENDING: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "library.view_and_freeze",  # 道案内のみ
    },
    # manual_help_kb_design.md §4-1: 需要側 + 供給側の両面計器。
    RULE_MANUAL_HELP_GAPS_PENDING: {
        "severity": SEVERITY_RECOMMENDED,
        "capability_id": "manual_help.view_gaps",
    },
    RULE_ASSISTANT_KB_UNDOCUMENTED: {
        "severity": SEVERITY_OPTIONAL,
        "capability_id": "assistant_kb.view_undocumented",
    },
    RULE_MANUAL_TODO_UNRESOLVED: {
        "severity": SEVERITY_OPTIONAL,
        "capability_id": "manual_kb.view_todos",
    },
}

# manual.help_gaps_pending: help_anchor が空（無ヒット）行の集計バケツキー。
# 実データの help_anchor は常に "manual/<audience>/<file>#<anchor>" 形式であり衝突しない。
_HELP_GAP_NO_HIT_BUCKET = "no_hit"

MAX_STEPS = 10

#: 取り込みの完全性レポートが保存される artifact の stage 名
#: （``core/document_pipeline/orchestrator.py::_record_document_completeness``）。
_COMPLETENESS_STAGE = "document_completeness"

# §8: 操作アシスタント初回ログイン cue の一度きりフラグ。専用テーブルを増やさず
# assistant_step_dismissals の 1 行で代用する（step_key はどのルールとも衝突しない）。
CUE_FIRST_LOGIN_KEY = "cue:first_login"


@dataclass
class NextStep:
    """1 件の Next Step（設計 §3 の dataclass。JSON シリアライズ可能）。"""

    step_key: str          # "{rule_id}:{target_id}" — dismissal の主キー
    rule_id: str            # ルールカタログの ID
    severity: str           # required | recommended | optional
    title: str              # 例: 「この教材からコースを作成する」
    reason: str             # 事実文 + 根拠（G6。煽り・督促・命令口調は禁止）
    capability_id: str      # 登録済み capability（G3, fail-closed）
    locate_plan: dict        # capability.locate_steps を target で具体化したもの
    target: dict             # {"material_id": ...} / {"course_id": ...}
    dismissible: bool = True  # v1 は全ルールで True（設計 §3.1）

    def to_dict(self) -> dict:
        return {
            "step_key": self.step_key,
            "rule_id": self.rule_id,
            "severity": self.severity,
            "title": self.title,
            "reason": self.reason,
            "capability_id": self.capability_id,
            "locate_plan": self.locate_plan,
            "target": self.target,
            "dismissible": self.dismissible,
        }


# ---------------------------------------------------------------------------
# 共通ヘルパ
# ---------------------------------------------------------------------------


def _iso(value: Any) -> str:
    if isinstance(value, datetime.datetime):
        return value.isoformat()
    return str(value or "")


def _locate_plan_for(
    capability_id: str, ctx: Optional[dict] = None, *, steps_limit: Optional[int] = None
) -> dict:
    """capability の locate_steps を ctx（{course_id: ...} 等）で具体化した dict。

    ``steps_limit`` は、既存 capability を再利用するルールが先頭の段（画面・コースの選択）
    だけを使うときの切り詰め（G3: 道案内の粒度のために capability を増やさない）。
    """
    cap = caps.get_capability(capability_id)
    if cap is None:
        return {"capability_id": capability_id, "steps": []}
    steps = cap.locate_steps_as_dicts(ctx or {})
    if steps_limit is not None:
        steps = steps[: max(0, int(steps_limit))]
    return {"capability_id": capability_id, "steps": steps}


def _make_step(
    *,
    rule_id: str,
    target_id: str,
    title: str,
    reason: str,
    target: dict,
    ctx: Optional[dict] = None,
    dismissible: bool = True,
    locate_steps_limit: Optional[int] = None,
) -> NextStep:
    rule = RULE_CATALOG[rule_id]
    capability_id = rule["capability_id"]
    return NextStep(
        step_key=f"{rule_id}:{target_id}",
        rule_id=rule_id,
        severity=rule["severity"],
        title=title,
        reason=reason,
        capability_id=capability_id,
        locate_plan=_locate_plan_for(capability_id, ctx, steps_limit=locate_steps_limit),
        target=target,
        dismissible=dismissible,
    )


def _course_has_atlas_node(data: dict) -> bool:
    """topics[].atlas_node_id が（章内・トップレベルいずれかで）1 つでも埋まっているか。

    走査自体は core/course_data.py::course_atlas_binding_facts に共通化済み
    （正本は Tier3-18 で core/status/projector.py から移設）。判定方針（このモジュールは
    cartridge_id 優先）はこちらに残す。
    """
    _, has_atlas_node = course_atlas_binding_facts(data)
    return has_atlas_node


def _course_needs_atlas_binding(data: dict) -> bool:
    """設計 §3.1: `data.cartridge_id` 明示が無く、かつ全 topics[].atlas_node_id が空のときのみ True。

    cartridge_id はあるが binding 途中（一部 topic だけ済み）のコースは対象外
    （設計テーブルの条件を文字通り AND として実装する）。
    """
    if not isinstance(data, dict):
        return True
    has_cartridge, has_atlas_node = course_atlas_binding_facts(data)
    if has_cartridge:
        return False
    return not has_atlas_node


# ---------------------------------------------------------------------------
# 各ルールの評価（決定論・非LLM。DB は読み取りのみ）
# ---------------------------------------------------------------------------


#: 教員がコース構築で使える教材（= 教材一覧に出る教材）の可視性条件。
#: ``api/routes/admin.py::list_materials`` の WHERE と同じ意味論を SQL 断片として持つ
#: （core は api.services を import しない。グループ所属は SQL 内で group_members に当てる）:
#:   - 本人所有（uploaded_by）
#:   - visibility='public'
#:   - visibility='group' かつ本人がその group に所属
#:   - object_group_permissions（object_type='document', viewer/editor）のグループに所属
#: ``list_materials`` の「共有コースの sources 経由」の開示は、コース構築の素材選択で
#: 教材そのものを選べる根拠ではない（コースへのアクセス = sources の閲覧）ため含めない。
_USABLE_MATERIAL_SQL = """
    d.filename IS NOT NULL
    AND (
        d.uploaded_by = CAST(:uid AS uuid)
        OR COALESCE(d.visibility, 'private') = 'public'
        OR (
            COALESCE(d.visibility, 'private') = 'group'
            AND d.group_id IS NOT NULL
            AND EXISTS (
                SELECT 1 FROM group_members gm
                WHERE gm.group_id = d.group_id AND gm.user_id = CAST(:uid AS uuid)
            )
        )
        OR EXISTS (
            SELECT 1
            FROM object_group_permissions dgp
            JOIN group_members gm2 ON gm2.group_id = dgp.group_id
            WHERE dgp.object_type = 'document'
              AND dgp.object_id = d.id::text
              AND dgp.permission IN ('viewer', 'editor')
              AND gm2.user_id = CAST(:uid AS uuid)
        )
    )
"""


def _material_availability(session, uid: str) -> tuple[bool, bool]:
    """(本人所有の教材があるか, 本人がコース構築で使える教材があるか) を返す。

    「使える」は所有を含む（所有している教材は使える教材でもある）。1 文の SQL で両方を読む。
    """
    row = session.execute(
        sa_text(f"""
            SELECT
                EXISTS (
                    SELECT 1 FROM documents WHERE uploaded_by = CAST(:uid AS uuid)
                ) AS owns_any,
                EXISTS (
                    SELECT 1 FROM documents d WHERE {_USABLE_MATERIAL_SQL}
                ) AS usable_any
        """),
        {"uid": uid},
    ).mappings().fetchone()
    if not row:
        return (False, False)
    owns_any = bool(row["owns_any"])
    usable_any = bool(row["usable_any"]) or owns_any
    return (owns_any, usable_any)


def _eval_materials_none(session, uid: str) -> list[tuple[NextStep, str]]:
    """本人がコース構築で使える教材が1件も無い（所有も公開・共有も無い）。

    IK-0363: 以前は所有だけを数えていたため、公開・共有教材でコースを作れる教員にも
    「登録されている教材がまだありません」と案内していた。判定の対象集合を「使える教材」
    （教材一覧と同じ可視性）に広げる。所有ゼロ・利用可能ありは
    ``materials.shared_available`` が案内する。
    """
    _owns_any, usable_any = _material_availability(session, uid)
    if usable_any:
        return []
    step = _make_step(
        rule_id=RULE_MATERIALS_NONE,
        target_id="global",
        title="教材をアップロードする",
        reason="登録されている教材がまだありません。",
        target={},
    )
    return [(step, "")]



def _owns_any_course(session, uid: str) -> bool:
    """本人が所有するコースが 1 件以上あるか（無ければ False。読めなければ False = 案内を消さない側に倒さない）。"""
    try:
        row = session.execute(
            sa_text("SELECT EXISTS (SELECT 1 FROM learning_courses WHERE user_id = CAST(:uid AS uuid)) AS owns_course"),
            {"uid": uid},
        ).mappings().fetchone()
    except Exception:  # noqa: BLE001
        return False
    if not row:
        return False
    try:
        return bool(row.get("owns_course", False))
    except AttributeError:
        return False


def _eval_materials_shared_available(session, uid: str) -> list[tuple[NextStep, str]]:
    """本人所有の教材は無いが、公開・共有された教材からコースを作れる（IK-0363）。

    - 点灯: 所有ゼロ かつ 使える教材（公開・グループ共有・教材の直接共有）が1件以上。
    - 消滅: 本人が教材を登録するか、使える教材が無くなれば導出されなくなる（G1）。
    - 事実文に件数を書かない（G6）。
    """
    owns_any, usable_any = _material_availability(session, uid)
    if owns_any or not usable_any:
        return []
    if _owns_any_course(session, uid):
        # 共有教材から既にコースを作っている教員には出さない（第 5 周: 公開まで終えた教員の一番上に残り続けた）
        return []
    step = _make_step(
        rule_id=RULE_MATERIALS_SHARED_AVAILABLE,
        target_id="global",
        title="共有されている教材からコースを作成する",
        reason=(
            "あなたが登録した教材はまだありませんが、共有されている教材からコースを作れます。"
        ),
        target={},
    )
    return [(step, "")]


def _eval_material_analysis_failed(session, uid: str) -> list[tuple[NextStep, str]]:
    rows = session.execute(
        sa_text(
            "SELECT id::text AS id, title, created_at FROM documents "
            "WHERE uploaded_by = CAST(:uid AS uuid) ORDER BY created_at ASC"
        ),
        {"uid": uid},
    ).mappings().fetchall()
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        doc_id = row["id"]
        ms = status_projector.project_material_status(session, doc_id)
        if ms.state != status_schema.MATERIAL_STATE_ANALYSIS_FAILED:
            continue
        title = row["title"] or doc_id
        reason = f"教材『{title}』の解析が失敗しました。"
        if ms.reason:
            reason += f"（{ms.reason}）"
        step = _make_step(
            rule_id=RULE_MATERIAL_ANALYSIS_FAILED,
            target_id=doc_id,
            title=f"教材『{title}』の解析状況を確認する",
            reason=reason,
            target={"material_id": doc_id},
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _eval_material_no_course(session, uid: str) -> list[tuple[NextStep, str]]:
    rows = session.execute(
        sa_text(
            "SELECT id::text AS id, source_path, title, created_at FROM documents "
            "WHERE uploaded_by = CAST(:uid AS uuid) ORDER BY created_at ASC"
        ),
        {"uid": uid},
    ).mappings().fetchall()
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        doc_id = row["id"]
        ms = status_projector.project_material_status(session, doc_id)
        if ms.state != status_schema.MATERIAL_STATE_ANALYZED:
            continue
        material_id = row["source_path"] or doc_id
        # sources[].material_id は documents.id / documents.source_path の
        # どちらでも参照されうる（_resolve_document の慣例）ため両方で突合する。
        used = session.execute(
            sa_text("""
                SELECT EXISTS (
                    SELECT 1 FROM learning_courses,
                         jsonb_array_elements(COALESCE(data->'sources', '[]'::jsonb)) AS src
                    WHERE src->>'material_id' IN (:doc_id, :material_id)
                )
            """),
            {"doc_id": doc_id, "material_id": material_id},
        ).scalar()
        if used:
            continue
        title = row["title"] or doc_id
        step = _make_step(
            rule_id=RULE_MATERIAL_NO_COURSE,
            target_id=doc_id,
            title=f"教材『{title}』からコースを作成する",
            reason=f"教材『{title}』はどのコースからも参照されていません。",
            target={"material_id": doc_id},
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _eval_course_not_published(session, uid: str) -> list[tuple[NextStep, str]]:
    rows = session.execute(
        sa_text("""
            SELECT id, title, created_at FROM learning_courses
            WHERE user_id = CAST(:uid AS uuid) AND is_template = TRUE AND is_published = FALSE
            ORDER BY created_at ASC
        """),
        {"uid": uid},
    ).mappings().fetchall()
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        cid = row["id"]
        title = row["title"] or cid
        step = _make_step(
            rule_id=RULE_COURSE_NOT_PUBLISHED,
            target_id=cid,
            title=f"コース『{title}』を公開する",
            reason=f"コース『{title}』はテンプレートとして登録されていますが、まだ公開されていません。",
            target={"course_id": cid},
            ctx={"course_id": cid},
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _eval_course_no_atlas_binding(session, uid: str) -> list[tuple[NextStep, str]]:
    rows = session.execute(
        sa_text(
            "SELECT id, title, data, created_at FROM learning_courses "
            "WHERE user_id = CAST(:uid AS uuid) ORDER BY created_at ASC"
        ),
        {"uid": uid},
    ).mappings().fetchall()
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        data = row["data"] if isinstance(row["data"], dict) else {}
        if not _course_needs_atlas_binding(data):
            continue
        # atlas_binding_lifecycle_design.md §5: 凍結待ちを仮予約済みのコースには
        # 二重督促しない（course.atlas_binding_ready ルールが凍結後に代わりに出る）。
        if course_atlas_binding_pending(data):
            continue
        cid = row["id"]
        title = row["title"] or cid
        step = _make_step(
            rule_id=RULE_COURSE_NO_ATLAS_BINDING,
            target_id=cid,
            title=f"コース『{title}』に学習マップを割り当てる",
            reason=f"コース『{title}』には学習マップ（分野の地図）が割り当てられていません。",
            target={"course_id": cid},
            ctx={"course_id": cid},
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _eval_course_atlas_binding_ready(session, uid: str) -> list[tuple[NextStep, str]]:
    """atlas_binding_lifecycle_design.md §5: 仮予約したドメインの骨格が凍結され、
    割り当てを完了できる状態（AND 条件: pending 非空 / 未バインドのまま /
    pending ドメインに凍結骨格あり / pending ドメインが active）。
    """
    rows = session.execute(
        sa_text(
            "SELECT id, title, data, created_at FROM learning_courses "
            "WHERE user_id = CAST(:uid AS uuid) ORDER BY created_at ASC"
        ),
        {"uid": uid},
    ).mappings().fetchall()
    skeleton_cache: dict[str, Any] = {}
    lifecycle_cache: dict[str, str] = {}
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        data = row["data"] if isinstance(row["data"], dict) else {}
        pending = course_atlas_binding_pending(data)
        if not pending:
            continue
        if not _course_needs_atlas_binding(data):
            continue
        if pending not in skeleton_cache:
            try:
                skeleton_cache[pending] = atlas_store.load_learner_skeleton(pending, session)
            except Exception:  # noqa: BLE001
                skeleton_cache[pending] = None
        if skeleton_cache[pending] is None:
            continue
        if pending not in lifecycle_cache:
            try:
                lifecycle_cache[pending] = atlas_store.domain_lifecycle(session, pending)
            except Exception:  # noqa: BLE001
                lifecycle_cache[pending] = "active"
        if lifecycle_cache[pending] != "active":
            continue
        cid = row["id"]
        title = row["title"] or cid
        step = _make_step(
            rule_id=RULE_COURSE_ATLAS_BINDING_READY,
            target_id=cid,
            title=f"コース『{title}』の学習マップ割り当てを完了する",
            reason=(
                f"保留中の分野『{pending}』の骨格が凍結され、"
                f"コース『{title}』の学習マップ割り当てを完了できます。"
            ),
            target={"course_id": cid},
            ctx={"course_id": cid},
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _eval_course_atlas_binding_stale(session, uid: str) -> list[tuple[NextStep, str]]:
    """atlas_binding_lifecycle_design.md §5: バインド済み node_id が現行凍結版に
    存在しない（改版で概念が削除・改名され、既存バインドが取り残された状態）。

    骨格の読みはドメイン単位で辞書キャッシュし、コースごとの N+1 を避ける。
    骨格が読めない（未凍結・DB 不通等）ドメインは判定不能として対象外にする
    （fail-closed。誤って stale と断定しない）。
    """
    rows = session.execute(
        sa_text(
            "SELECT id, title, data, created_at FROM learning_courses "
            "WHERE user_id = CAST(:uid AS uuid) ORDER BY created_at ASC"
        ),
        {"uid": uid},
    ).mappings().fetchall()
    skeleton_cache: dict[str, Any] = {}
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        data = row["data"] if isinstance(row["data"], dict) else {}
        cartridge_id = course_cartridge_id(data)
        if not cartridge_id:
            continue
        if cartridge_id not in skeleton_cache:
            try:
                skeleton_cache[cartridge_id] = atlas_store.load_learner_skeleton(cartridge_id, session)
            except Exception:  # noqa: BLE001
                skeleton_cache[cartridge_id] = None
        skeleton = skeleton_cache[cartridge_id]
        if skeleton is None:
            continue
        known_ids = set(skeleton.concept_ids()) | set(skeleton.region_ids())
        stale_count = 0
        for topic in iter_all_topics(data):
            node_id = topic.get("atlas_node_id")
            if node_id and node_id not in known_ids:
                stale_count += 1
        if stale_count == 0:
            continue
        cid = row["id"]
        title = row["title"] or cid
        step = _make_step(
            rule_id=RULE_COURSE_ATLAS_BINDING_STALE,
            target_id=cid,
            title=f"コース『{title}』の学習マップ対応を確認する",
            reason=(
                f"コース『{title}』のトピック対応の一部が、"
                "現在の地図に存在しない概念を指しています。"
            ),
            target={"course_id": cid},
            ctx={"course_id": cid},
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _eval_course_audio_missing(session, uid: str) -> list[tuple[NextStep, str]]:
    rows = session.execute(
        sa_text(
            "SELECT id, title, created_at FROM learning_courses "
            "WHERE user_id = CAST(:uid AS uuid) ORDER BY created_at ASC"
        ),
        {"uid": uid},
    ).mappings().fetchall()
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        cid = row["id"]
        cs = status_projector.project_course_status(session, cid)
        script_has_content = cs.script_status in (
            status_schema.SCRIPT_STATUS_GENERATED,
            status_schema.SCRIPT_STATUS_PARTIAL,
        )
        audio_incomplete = cs.audio_status in (
            status_schema.AUDIO_STATUS_NONE,
            status_schema.AUDIO_STATUS_PARTIAL,
        )
        if not (script_has_content and audio_incomplete):
            continue
        title = row["title"] or cid
        step = _make_step(
            rule_id=RULE_COURSE_AUDIO_MISSING,
            target_id=cid,
            title=f"コース『{title}』の音声を生成する",
            reason=f"コース『{title}』は原稿が生成されていますが、音声が未生成のチャンクが残っています。",
            target={"course_id": cid},
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _eval_figure_unreviewed_modes(session, uid: str) -> list[tuple[NextStep, str]]:
    """N13: 本人所有の教材に、AI が分類したが未レビューの図・画像がある（#496）。

    「AI 分類済み」= `suggested_mode <> 'unknown'`（migration 052 の既定値のままの行は
    分類が走っていないため対象にしない）。「未レビュー」= `mode_review_status = 'pending'`。
    レビューが済めば行の状態が変わり項目は自動消滅する（G1: 完了フラグを持たない）。
    """
    rows = session.execute(
        sa_text("""
            SELECT d.id::text AS id, d.source_path, d.title, d.created_at,
                   count(*) AS pending_count
            FROM documents d
            -- migration 080 以降 document_figures.document_id は uuid + FK なので
            -- documents.id とそのまま突き合わせる（文字列化しない）。
            JOIN document_figures f ON f.document_id = d.id
            WHERE d.uploaded_by = CAST(:uid AS uuid)
              AND f.status = 'extracted'
              AND f.mode_review_status = 'pending'
              AND f.suggested_mode <> 'unknown'
            GROUP BY d.id, d.source_path, d.title, d.created_at
            ORDER BY d.created_at ASC
        """),
        {"uid": uid},
    ).mappings().fetchall()
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        doc_id = row["id"]
        title = row["title"] or doc_id
        count = int(row["pending_count"] or 0)
        # locate の material_row アンカーは教材一覧の data-material-id（= source_path）で
        # 行解決するため、ctx には source_path 優先の id を渡す（_eval_material_no_course と同じ慣例）。
        material_row_id = row["source_path"] or doc_id
        step = _make_step(
            rule_id=RULE_FIGURE_UNREVIEWED_MODES,
            target_id=doc_id,
            title=f"教材『{title}』の図・画像の分類を確認する",
            reason=f"教材『{title}』に、AI が分類してまだ確認されていない図・画像があります。",
            target={"material_id": doc_id},
            ctx={"material_id": material_row_id},
        )
        out.append((step, _iso(row["created_at"])))
    return out


#: 成果物 run（採用 run）の解決。``persistence.resolve_artifact_runs`` の "adopted"
#: ポリシと同じ式を SQL 断片として持つ（core/admin_assistant は persistence を import
#: しない。ポリシの意味は P0-8 の1語彙「adopted」で、latest は使わない）。
_ADOPTED_RUN_SQL = """
    SELECT d.id AS document_id, d.source_path, d.title, d.created_at,
           COALESCE(
               d.active_analysis_run_id,
               (SELECT r2.id FROM document_analysis_runs r2
                 WHERE r2.document_id = d.id AND r2.status = 'completed'
                 ORDER BY r2.completed_at DESC NULLS LAST, r2.created_at DESC, r2.id DESC
                 LIMIT 1)
           ) AS run_id
    FROM documents d
    WHERE d.uploaded_by = CAST(:uid AS uuid)
"""

#: 事実文に並べる完全性の理由の上限（件数は書かない — 名前だけを列挙する, G6）。
_COMPLETENESS_MAX_REASONS_IN_REASON = 2


def _eval_material_explanations_skipped(session, uid: str) -> list[tuple[NextStep, str]]:
    """要素の二層説明が、日次上限に達したため 1 件も生成されていない教材（2026-09-19）。

    - 点灯: 採用 run の ``stage_outputs.contextual_explanation.skipped_by_limit`` が真で、
      かつその教材に生きた要素の説明（``kind='contextual'`` / 議論のきっかけを除く /
      ``candidate`` または ``approved``）が1件も無い。
    - 消滅: 説明が1件でも生成されれば導出されなくなる（G1: 完了フラグを持たない）。
    - 事実文に件数・残回数を書かない（G6 / 原則4）。上限の意味論は変えない — **見えるようにする**。
    """
    rows = session.execute(
        sa_text(f"""
            WITH adopted AS ({_ADOPTED_RUN_SQL})
            SELECT a.document_id::text AS id, a.source_path, a.title, a.created_at
            FROM adopted a
            JOIN document_analysis_runs r ON r.id = a.run_id
            WHERE (r.stage_outputs -> 'contextual_explanation' ->> 'skipped_by_limit') = 'true'
              AND NOT EXISTS (
                  SELECT 1 FROM element_explanations e
                  WHERE e.document_id = a.document_id
                    AND e.kind = :kind AND e.role IS NULL
                    AND e.status IN (:candidate, :approved)
              )
            ORDER BY a.created_at ASC
        """),
        {
            "uid": uid,
            "kind": element_explanations_store.KIND_CONTEXTUAL,
            "candidate": element_explanations_store.STATUS_CANDIDATE,
            "approved": element_explanations_store.STATUS_APPROVED,
        },
    ).mappings().fetchall()
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        doc_id = row["id"]
        title = row["title"] or doc_id
        material_row_id = row["source_path"] or doc_id
        step = _make_step(
            rule_id=RULE_MATERIAL_EXPLANATIONS_SKIPPED,
            target_id=doc_id,
            title=f"教材『{title}』の要素の説明を確認する",
            reason=(
                f"教材『{title}』は解析が完了していますが、要素の説明は当日の実行上限に達したため"
                "生成されていません。"
            ),
            target={"material_id": doc_id},
            ctx={"material_id": material_row_id},
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _eval_material_ingest_incomplete(session, uid: str) -> list[tuple[NextStep, str]]:
    """取り込みの完全性チェックが「完全ではない」と記録している教材（2026-09-19）。

    - 点灯: 採用 run の ``document_completeness`` artifact が ``complete=false``。
    - 消滅: 取り込み直しで ``complete=true`` になれば導出されなくなる
      （G1: 完了フラグを持たない）。見送りは既存の dismiss（G5）で保持される。
    - 理由は ``core/coverage_facts.py`` の事実文をそのまま並べる（数字を書かない, G6）。
    """
    rows = session.execute(
        sa_text(f"""
            WITH adopted AS ({_ADOPTED_RUN_SQL})
            SELECT a.document_id::text AS id, a.source_path, a.title, a.created_at,
                   art.payload AS payload
            FROM adopted a
            JOIN document_analysis_artifacts art
              ON art.run_id = a.run_id AND art.stage = :stage
            WHERE (art.payload ->> 'complete') = 'false'
            ORDER BY a.created_at ASC
        """),
        {"uid": uid, "stage": _COMPLETENESS_STAGE},
    ).mappings().fetchall()
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        payload = row["payload"] if isinstance(row["payload"], dict) else {}
        reasons = payload.get("review_reasons")
        reasons = [str(r) for r in reasons] if isinstance(reasons, (list, tuple)) else []
        facts: list[str] = []
        for reason in reasons:
            fact = coverage_facts.completeness_fact(reason)
            if fact not in facts:
                facts.append(fact)
        doc_id = row["id"]
        title = row["title"] or doc_id
        material_row_id = row["source_path"] or doc_id
        detail = "".join(facts[:_COMPLETENESS_MAX_REASONS_IN_REASON])
        if len(facts) > _COMPLETENESS_MAX_REASONS_IN_REASON:
            detail += "ほかにも記録があります。"
        step = _make_step(
            rule_id=RULE_MATERIAL_INGEST_INCOMPLETE,
            target_id=doc_id,
            title=f"教材『{title}』の取り込み状況を確認する",
            reason=(
                f"教材『{title}』は、原本のすべてを取り込めたとは確認できていません。{detail}"
            ),
            target={"material_id": doc_id},
            ctx={"material_id": material_row_id},
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _eval_material_analysis_llm_failed(session, uid: str) -> list[tuple[NextStep, str]]:
    """解析中に AI の応答が得られなかった記録が残る教材（IK-0362 / IK-0715）。

    - 点灯: 採用 run の ``stage_outputs.llm_failures`` が存在する（orchestrator が完了時に
      U層 ``llm_usage_events`` の失敗行から書く）、または ``core.analysis_degradation`` の
      投影が ``degraded``（agent が打ち切り・提供元障害で決定論の代替／空の成果に落ちた。
      打ち切りは U層に失敗行を残さないので ``llm_failures`` だけでは点かなかった — IK-0715）。
      判定は投影の 1 関数が持ち、教材行のチップ・グラフレビューのバナーと同じ根拠で点く。
    - 消滅: 再実行して縮退の無い run が採用されれば導出されなくなる（G1）。
    - 事実文に件数・提供元の生メッセージ・URL を書かない（G6 / 原則4）。利用上限・残高の
      制限による失敗は ``rate_limited`` を見て言い分ける。
    """
    rows = session.execute(
        sa_text(f"""
            WITH adopted AS ({_ADOPTED_RUN_SQL})
            SELECT a.document_id::text AS id, a.source_path, a.title, a.created_at,
                   r.stage_outputs -> 'llm_failures' AS llm_failures,
                   r.stage_outputs -> 'analysis_degradation' AS analysis_degradation,
                   r.stage_outputs -> 'component_assembly' AS component_assembly
            FROM adopted a
            JOIN document_analysis_runs r ON r.id = a.run_id
            WHERE jsonb_typeof(r.stage_outputs -> 'llm_failures') = 'object'
               OR (r.stage_outputs -> 'analysis_degradation' ->> 'status') = 'degraded'
               OR (r.stage_outputs -> 'component_assembly' ->> 'fallback') = 'true'
            ORDER BY a.created_at ASC
        """),
        {"uid": uid},
    ).mappings().fetchall()
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        llm_failures = row.get("llm_failures")
        doc_id = row["id"]
        title = row["title"] or doc_id
        material_row_id = row["source_path"] or doc_id
        if llm_failures is not None:
            block = llm_failures if isinstance(llm_failures, dict) else {}
            rate_limited = block.get("rate_limited") is True
            if rate_limited:
                cause = "AI 提供元の利用上限または残高の制限により呼び出しが受け付けられず"
            else:
                cause = "AI 提供元の呼び出しが失敗し"
            reason = (
                f"教材『{title}』の解析中に{cause}、成果の一部が欠けている可能性があります。"
                "再実行で補えます。"
            )
        else:
            stage_outputs: dict = {}
            for key in ("analysis_degradation", "component_assembly"):
                value = row.get(key)
                if isinstance(value, dict):
                    stage_outputs[key] = value
            view = analysis_degradation.public_view(
                analysis_degradation.summarize_run_degradation(stage_outputs)
            )
            if view["status"] != analysis_degradation.STATUS_DEGRADED:
                continue
            reason = (
                f"教材『{title}』の解析は完了していますが、一部は AI の応答が得られず"
                f"決定論の代替で作られています。{view['facts'][0] if view['facts'] else ''}"
                "再実行で補えます。"
            )
        step = _make_step(
            rule_id=RULE_MATERIAL_ANALYSIS_LLM_FAILED,
            target_id=doc_id,
            title=f"教材『{title}』の解析をやり直す",
            reason=reason,
            target={"material_id": doc_id},
            ctx={"material_id": material_row_id},
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _ref_to_document_id(session, refs) -> dict[str, str]:
    """教材 ref（documents.id / source_path）→ documents.id。正本は core/document_refs。"""
    resolved = _document_refs.resolve_document_refs(session, sorted(refs))
    return {ref: entry["document_id"] for ref, entry in resolved.items() if entry.get("document_id")}


def _eval_course_discuss_opening_unreviewed(session, uid: str) -> list[tuple[NextStep, str]]:
    """discuss_opening_authoring_design.md §6.2: 所有コースのソース論文に、未確認の
    「議論のきっかけ」（``element_type='document'`` / ``role='discussion_seed'`` の
    ``candidate``）が残っている。

    - 点灯: 当該 document に ``candidate`` が1件以上ある。
    - 消滅: 全件が ``approved`` / ``dismissed`` になれば導出されなくなる
      （G1: 完了フラグを持たない）。
    - 抑止: **過去に全却下された document は再点灯させない** — その document の
      ``dismissed`` が1件以上あり ``approved`` が0件なら、再解析で新しい ``candidate``
      が積まれても点灯しない（却下履歴からの導出。同じ判断を再解析ごとに求めない, G4）。
      承認が1件でもある document は「使っている素材」なので通常どおり点灯する。

    クエリは3本（コース / document 解決 / 素材の status 集計）で、コースごとの N+1 は
    作らない。コースのソース参照の走査は ``core/course_data.py`` のアクセサに委譲する。
    """
    rows = session.execute(
        sa_text(
            "SELECT id, title, data, created_at FROM learning_courses "
            "WHERE user_id = CAST(:uid AS uuid) ORDER BY created_at ASC"
        ),
        {"uid": uid},
    ).mappings().fetchall()

    courses: list[tuple[Any, list[str]]] = []
    refs: set[str] = set()
    for row in rows:
        data = row["data"] if isinstance(row["data"], dict) else {}
        material_ids = [str(m) for m in course_source_material_ids(data) if m]
        if not material_ids:
            continue
        courses.append((row, material_ids))
        refs.update(material_ids)
    if not refs:
        return []

    # sources[].material_id は documents.id / documents.source_path のどちらでも
    # 参照されうる。両形の突き合わせは core/document_refs に委ねる（IK-0550）。
    ref_to_doc = _ref_to_document_id(session, refs)
    if not ref_to_doc:
        return []

    seed_rows = session.execute(
        sa_text("""
            SELECT document_id::text AS document_id, status, count(*) AS cnt
            FROM element_explanations
            WHERE element_type = :element_type AND role = :role
              AND document_id::text = ANY(:doc_ids)
            GROUP BY document_id, status
        """),
        {
            "element_type": element_explanations_store.ELEMENT_TYPE_DOCUMENT,
            "role": element_explanations_store.ROLE_DISCUSSION_SEED,
            "doc_ids": sorted(set(ref_to_doc.values())),
        },
    ).mappings().fetchall()
    counts_by_document: dict[str, dict[str, int]] = {}
    for row in seed_rows:
        bucket = counts_by_document.setdefault(str(row["document_id"]), {})
        bucket[str(row["status"] or "")] = int(row["cnt"] or 0)

    out: list[tuple[NextStep, str]] = []
    for row, material_ids in courses:
        pending = 0
        anchor_ref = ""
        seen_documents: set[str] = set()
        for ref in material_ids:
            doc_id = ref_to_doc.get(ref)
            if not doc_id or doc_id in seen_documents:
                continue
            seen_documents.add(doc_id)
            counts = counts_by_document.get(doc_id) or {}
            candidate = counts.get(element_explanations_store.STATUS_CANDIDATE, 0)
            if candidate <= 0:
                continue
            dismissed = counts.get(element_explanations_store.STATUS_DISMISSED, 0)
            approved = counts.get(element_explanations_store.STATUS_APPROVED, 0)
            if dismissed > 0 and approved == 0:
                continue
            pending += candidate
            if not anchor_ref:
                anchor_ref = ref
        if pending <= 0:
            continue
        cid = row["id"]
        title = row["title"] or cid
        step = _make_step(
            rule_id=RULE_COURSE_DISCUSS_OPENING_UNREVIEWED,
            target_id=cid,
            title=f"コース『{title}』の議論のきっかけを確認する",
            reason=(
                f"コース『{title}』のソース論文に、未確認の議論のきっかけがあります。"
            ),
            target={"course_id": cid, "material_id": ref_to_doc.get(anchor_ref, "")},
            # locate の行アンカーは教材一覧の data-material-id（= source_path）で
            # 行解決するため、ctx には sources[].material_id をそのまま渡す。
            ctx={"material_id": anchor_ref},
        )
        out.append((step, _iso(row["created_at"])))
    return out


# 前提知識の被覆判定（是正 F4）の上限。同期・非LLM の投影なので、1 回の評価で
# 走らせる照合は決定論的に切り詰める（超過分は次回の評価で見える — G1 と同型）。
_PREREQ_MAX_TERMS_PER_EVALUATION = 30
_PREREQ_MAX_DOCUMENTS_PER_EVALUATION = 60
_PREREQ_MIN_TERM_LENGTH = 2
_PREREQ_MAX_NAMES_IN_REASON = 3


def _escape_like(term: str) -> str:
    """ILIKE パターンに埋め込むための最小エスケープ（`\\` / `%` / `_`）。"""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _course_prerequisite_terms(data: dict) -> list[str]:
    """コースの topics[].prerequisites のうち、コース内トピックに対応が無い名前。

    走査は course_data アクセサ（iter_all_topics）に委譲する。判定は
    ``services.check_prerequisites`` の①と同じ「topic.title との小文字一致」。
    """
    titles: set[str] = set()
    names: list[str] = []
    seen: set[str] = set()
    for topic in iter_all_topics(data):
        title = str(topic.get("title") or "").strip().casefold()
        if title:
            titles.add(title)
    for topic in iter_all_topics(data):
        for prereq in (topic.get("prerequisites") or []):
            raw = prereq.get("name", prereq) if isinstance(prereq, dict) else prereq
            name = str(raw or "").strip()
            key = name.casefold()
            if not name or len(name) < _PREREQ_MIN_TERM_LENGTH or key in seen:
                continue
            seen.add(key)
            if key in titles:
                continue
            names.append(name)
    return names


def _eval_course_prerequisite_uncovered(session, uid: str) -> list[tuple[NextStep, str]]:
    """是正 F4: 前提知識に対応する資料がコーパスに無いコース。

    - 判定は決定論・非LLM（G2）。コース内トピックの題名一致（①）と、コースのソース
      資料の本文への逐語一致（②の軽量プロキシ = ILIKE）だけを見る。学習者の痕跡・
      習得状態は一切入力にしない（原則5）。
    - 点灯: 対応が見つからない前提が1件以上ある。消滅: 前提を扱う資料を足すか、
      コースの前提記述を直せば自動で消える（G1: 完了フラグを持たない）。
    - 事実文に件数を書かない（G6 / 原則4）。名前は最大3件 + 「など」。

    クエリは3本（コース / document 解決 / 逐語一致）で、コースごとの N+1 は作らない。
    """
    rows = session.execute(
        sa_text(
            "SELECT id, title, data, created_at FROM learning_courses "
            "WHERE user_id = CAST(:uid AS uuid) ORDER BY created_at ASC"
        ),
        {"uid": uid},
    ).mappings().fetchall()

    courses: list[tuple[Any, list[str], list[str]]] = []
    refs: set[str] = set()
    terms: list[str] = []
    for row in rows:
        data = row["data"] if isinstance(row["data"], dict) else {}
        course_terms = _course_prerequisite_terms(data)
        if not course_terms:
            continue
        material_ids = [str(m) for m in course_source_material_ids(data) if m]
        courses.append((row, course_terms, material_ids))
        refs.update(material_ids)
        for term in course_terms:
            if term not in terms:
                terms.append(term)
    if not courses:
        return []

    terms = terms[:_PREREQ_MAX_TERMS_PER_EVALUATION]

    # sources[].material_id は documents.id / documents.source_path のどちらでも
    # 参照されうる。両形の突き合わせは core/document_refs に委ねる（IK-0550）。
    ref_to_doc = _ref_to_document_id(session, refs) if refs else {}

    doc_ids = sorted(set(ref_to_doc.values()))[:_PREREQ_MAX_DOCUMENTS_PER_EVALUATION]

    # (term, document_id) の逐語一致集合。プレースホルダ名は連番で生成し、前提名は
    # バインドパラメータ経由でのみ渡す（SQL に値を文字列連結しない）。
    covered: dict[str, set[str]] = {}
    if terms and doc_ids:
        # 型を明示（VALUES の無型パラメータで «could not determine data type» を出さない）。
        values_sql = ", ".join(f"(CAST(:t{i} AS text))" for i in range(len(terms)))
        params: dict[str, Any] = {"doc_ids": doc_ids}
        for i, term in enumerate(terms):
            params[f"t{i}"] = _escape_like(term)
        match_rows = session.execute(
            sa_text(
                f"WITH terms(term) AS (VALUES {values_sql}) "
                "SELECT DISTINCT t.term AS term, m.document_id::text AS document_id "
                "FROM terms t JOIN LATERAL ("
                "  SELECT c.document_id FROM chunks c "
                "  WHERE c.document_id::text = ANY(:doc_ids) "
                "    AND c.text ILIKE '%' || t.term || '%' ESCAPE '\\' "
                "  LIMIT 20"
                ") m ON TRUE"
            ),
            params,
        ).mappings().fetchall()
        for row in match_rows:
            covered.setdefault(str(row["term"]), set()).add(str(row["document_id"]))

    # 照合済みの前提名（エスケープ後の値で戻ってくる）を元の名前へ引き直す。
    covered_by_original: dict[str, set[str]] = {}
    for term in terms:
        hits = covered.get(_escape_like(term))
        if hits:
            covered_by_original[term] = hits

    out: list[tuple[NextStep, str]] = []
    for row, course_terms, material_ids in courses:
        course_docs = {ref_to_doc[ref] for ref in material_ids if ref in ref_to_doc}
        uncovered: list[str] = []
        for term in course_terms:
            if term not in terms:
                continue  # 上限で切り詰めた分は次回の評価で見る
            if course_docs & covered_by_original.get(term, set()):
                continue
            uncovered.append(term)
        if not uncovered:
            continue
        cid = row["id"]
        title = row["title"] or cid
        listed = "".join(f"「{n}」" for n in uncovered[:_PREREQ_MAX_NAMES_IN_REASON])
        if len(uncovered) > _PREREQ_MAX_NAMES_IN_REASON:
            listed += "など"
        step = _make_step(
            rule_id=RULE_COURSE_PREREQUISITE_UNCOVERED,
            target_id=cid,
            title=f"コース『{title}』の前提知識に対応する資料を確認する",
            reason=(
                f"コース『{title}』のトピックに書かれた前提知識のうち、コース内のトピックにも、"
                f"コースのソース資料の本文にも対応が見つからないものがあります（{listed}）。"
                "受講者がこの前提の説明を求めたときは、資料に基づかない説明"
                "（出所ラベル「モデル生成」）として返ります。"
            ),
            target={"course_id": cid},
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _course_bundled_refs(data: dict) -> tuple[list[str], list[str], list[str]]:
    """コースの topics が束ねている論理要素・主張・学ぶ単位の参照を集める（重複排除・順序保存）。

    `linked_component_ids` は agent ID / DB UUID のどちらでも入りうる（突合は呼び出し側で
    両方見る）。`units[].unit_id` は**読むだけ**で、`learning_units` 表を JOIN しない
    （表が無い環境でもこのルールが落ちないようにする。unit 経由の承認状態の追随は
    learning_units_design.md §11 の非スコープ）。
    """
    component_refs: list[str] = []
    claim_refs: list[str] = []
    unit_ids: list[str] = []
    seen_components: set[str] = set()
    seen_claims: set[str] = set()
    seen_units: set[str] = set()
    for topic in iter_all_topics(data):
        for raw in topic.get("linked_component_ids") or []:
            ref = str(raw or "").strip()
            if ref and ref not in seen_components:
                seen_components.add(ref)
                component_refs.append(ref)
        for raw in topic.get("linked_claim_ids") or []:
            ref = str(raw or "").strip()
            if ref and ref not in seen_claims:
                seen_claims.add(ref)
                claim_refs.append(ref)
        for unit in topic.get("units") or []:
            if not isinstance(unit, dict):
                continue
            unit_id = str(unit.get("unit_id") or "").strip()
            if unit_id and unit_id not in seen_units:
                seen_units.add(unit_id)
                unit_ids.append(unit_id)
    return component_refs, claim_refs, unit_ids


#: 「教員が確認した」とみなす review_status（P2-R8）。`teacher_approved` だけを見ると、
#: グラフ対話レビューや説明レビューで実際に確認済みの `teacher_reviewed` / `endorsed` の
#: コースが「未確認」として恒久点灯し、To-Do が事実と食い違う。承認語彙の増減は
#: ここ1箇所で扱う（各評価器に散らさない）。
APPROVED_REVIEW_STATUSES: tuple[str, ...] = (
    "teacher_approved",
    "teacher_reviewed",
    "endorsed",
)


def _approved_refs(session, table: str, refs: list[str]) -> set[str]:
    """`refs` のうち教員が確認した（:data:`APPROVED_REVIEW_STATUSES`）行に到達するものだけを返す。

    突合は DB UUID（`id::text`）と agent ID（`source_scope.legacy_ids` の要素）の両方。
    読むのは live ビュー（KO5: 基表を SELECT してよいのは persistence / deletion のみ）。
    """
    if not refs:
        return set()
    rows = session.execute(
        sa_text(
            "SELECT DISTINCT ref FROM ("
            f"  SELECT t.id::text AS ref FROM {table} t"
            "   WHERE t.review_status = ANY(:approved) AND t.id::text = ANY(:refs)"
            "  UNION"
            f"  SELECT lid AS ref FROM {table} t,"
            "   LATERAL jsonb_array_elements_text("
            "     CASE WHEN jsonb_typeof(t.source_scope->'legacy_ids') = 'array'"
            "          THEN t.source_scope->'legacy_ids' ELSE '[]'::jsonb END) AS lid"
            "   WHERE t.review_status = ANY(:approved) AND lid = ANY(:refs)"
            ") m"
        ),
        {"refs": sorted(set(refs)), "approved": list(APPROVED_REVIEW_STATUSES)},
    ).mappings().fetchall()
    return {str(row["ref"]) for row in rows if row["ref"]}


def _eval_course_delivered_unreviewed(session, uid: str) -> list[tuple[NextStep, str]]:
    """P2-5（learning_units_design.md §7・オーナー判断 O-5）: 公開済みのコースが束ねている
    論理要素・主張に、教員が承認したものが1件も無い。

    - 対象は本人所有・`is_published = TRUE` のコースだけ（下書きは対象外 — 配信されて
      いない状態で「配信されています」とは書けない）。
    - 束ねが 0 件のコースには出さない（承認対象が無いのは別の事実で、これは
      「承認を経ずに配信されている」ルールではない）。
    - 事実文に件数を書かない（LU5）。配信は止めない — 教員に事実を見せるだけ（LU8 / RR7）。
    - 承認が1件でも付けば項目は自動消滅する（G1: 完了フラグを持たない）。
    """
    rows = session.execute(
        sa_text("""
            SELECT id, title, data, created_at FROM learning_courses
            WHERE user_id = CAST(:uid AS uuid) AND is_published = TRUE
            ORDER BY created_at ASC
        """),
        {"uid": uid},
    ).mappings().fetchall()

    courses: list[tuple[Any, list[str], list[str], list[str]]] = []
    all_component_refs: list[str] = []
    all_claim_refs: list[str] = []
    for row in rows:
        data = row["data"] if isinstance(row["data"], dict) else {}
        component_refs, claim_refs, _unit_ids = _course_bundled_refs(data)
        if not component_refs and not claim_refs:
            continue
        material_ids = [str(m) for m in course_source_material_ids(data) if m]
        courses.append((row, component_refs, claim_refs, material_ids))
        all_component_refs.extend(component_refs)
        all_claim_refs.extend(claim_refs)
    if not courses:
        return []

    approved_components = _approved_refs(session, "theory_components_live", all_component_refs)
    approved_claims = _approved_refs(session, "theory_claims_live", all_claim_refs)

    out: list[tuple[NextStep, str]] = []
    for row, component_refs, claim_refs, material_ids in courses:
        if approved_components.intersection(component_refs):
            continue
        if approved_claims.intersection(claim_refs):
            continue
        cid = row["id"]
        title = row["title"] or cid
        material_id = material_ids[0] if material_ids else ""
        target: dict = {"course_id": cid}
        ctx: dict = {"course_id": cid}
        if material_id:
            target["material_id"] = material_id
            ctx["material_id"] = material_id
        step = _make_step(
            rule_id=RULE_COURSE_DELIVERED_UNREVIEWED,
            target_id=cid,
            title=f"コース『{title}』が使っている解析結果を確認する",
            reason=(
                f"コース『{title}』は、解析結果の確認（承認）を経ずに配信されています。"
            ),
            target=target,
            ctx=ctx,
        )
        out.append((step, _iso(row["created_at"])))
    return out


def _eval_method_card_unclear_pending(session, uid: str) -> list[tuple[NextStep, str]]:
    """手法のカードの「まだ分からない」（method_cards_design.md §9.1・MC-O2）。

    k-匿名の集約（``core/method_cards/unclear.py::aggregate_unclear`` — k 未満は返らない・件数は
    レンジだけ）に出たカードのうち、声の版より新しい凍結版が無いものを 1 カード 1 件で点灯する。
    新しい版を凍結すれば消える（完了フラグなし = G1）。件数を理由の文に書かない（G6 / MC7）。
    特定教員の所有物に紐づかない全体計器のため ``uid`` は使わない。
    """
    del uid
    from core.method_cards import store as method_card_store
    from core.method_cards import unclear as method_card_unclear

    rows = method_card_unclear.aggregate_unclear(session)
    if not rows:
        return []
    cards = method_card_store.load_cards(session)
    latest = {key: int(row.get("latest_version_no") or 0) for key, row in cards.items()}
    out: list[tuple[NextStep, str]] = []
    for row in method_card_unclear.pending_rows(rows, latest):
        card_key = str(row.get("card_key") or "")
        card = cards.get(card_key) or {}
        name = str(card.get("name") or "") or card_key
        version_no = int(row.get("version_no") or 0)
        step = _make_step(
            rule_id=RULE_METHOD_CARD_UNCLEAR_PENDING,
            target_id=f"{card_key}@{version_no}",
            title=f"手法のカード『{name}』を見直す",
            reason=(
                f"手法のカード『{name}』の版 {version_no} に、複数の受講者が「まだ分からない」を"
                "示しています。この版より新しい版はまだ凍結されていません。"
            ),
            target={"card_key": card_key, "entry_id": str(card.get("entry_id") or "")},
        )
        out.append((step, ""))
    return out


def _eval_manual_help_gaps_pending(session, uid: str) -> list[tuple[NextStep, str]]:
    """需要側計器（manual_help_kb_design.md §4-1）: 学生 HELP ルートの

    「無ヒット（payload.no_hit）」または「未整備節ヒット（payload.documented=false）」を
    anchor 単位（無ヒットは専用バケツ `_HELP_GAP_NO_HIT_BUCKET`）で集計し、k-匿名
    （`core/privacy.py` 正本、リテラル再定義しない）を満たすセルのみ点灯する。
    質問逐語・ユーザー特定情報は集計に使わない（P3。SQL は count のみ読む）。
    書き直し/削除で `status='superseded'` になった痕跡は除外する（機能3 と同型）。
    このルールは特定教員の所有物に紐づかない全体計器のため `uid` は使わない
    （他ルールと同一の評価関数シグネチャに揃えるための引数）。
    """
    del uid
    rows = session.execute(
        sa_text("""
            SELECT COALESCE(NULLIF(payload->>'help_anchor', ''), :no_hit_bucket) AS bucket_key,
                   count(*) AS cnt,
                   max(created_at) AS last_seen
            FROM interest_traces
            WHERE kind = 'help_usage'
              AND status <> 'superseded'
              AND (
                    COALESCE((payload->>'no_hit')::boolean, false) = true
                    OR COALESCE((payload->>'documented')::boolean, true) = false
              )
            GROUP BY bucket_key
        """),
        {"no_hit_bucket": _HELP_GAP_NO_HIT_BUCKET},
    ).mappings().fetchall()
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        count = int(row["cnt"] or 0)
        if not privacy.meets_k_anonymity(count):
            continue
        bucket_key = row["bucket_key"]
        count_range = privacy.bucket_count_range(count)
        if bucket_key == _HELP_GAP_NO_HIT_BUCKET:
            title = "使い方に関する質問（該当節なし）を確認する"
            reason = (
                "受講者からの使い方に関する質問で、マニュアルに一致する説明が見つからない"
                f"ケースが複数（{count_range}件）あります。"
            )
            target = {"anchor": None}
        else:
            # 表示は人間可読な節タイトルを優先し、索引から引けないときだけ
            # anchor パスへ縮退する（引用の正本は target.anchor に保持）。
            label = help_manual.section_title_for_citation(bucket_key) or (
                bucket_key[len("manual/"):] if bucket_key.startswith("manual/") else bucket_key
            )
            title = f"受講者マニュアルの『{label}』節を確認する"
            reason = (
                f"受講者マニュアルの『{label}』節への質問が複数（{count_range}件）ありますが、"
                "説明が未整備です。"
            )
            target = {"anchor": bucket_key}
        step = _make_step(
            rule_id=RULE_MANUAL_HELP_GAPS_PENDING,
            target_id=bucket_key,
            title=title,
            reason=reason,
            target=target,
        )
        out.append((step, _iso(row["last_seen"])))
    return out


def _eval_assistant_kb_undocumented(session, uid: str) -> list[tuple[NextStep, str]]:
    """供給側計器（manual_help_kb_design.md §4-1）: capability registry のうち

    操作KB（`docs/admin_operations/*.md`）に対応節が無い・空の（= `documented=False`,
    admin_assistant/knowledge.py の判定と同一基準）ものを1件に集約して To-Do 化する。
    DB を読まない（capability registry + KB 索引のみの純投影）。
    """
    del session, uid
    undocumented_titles: list[str] = []
    for cap in caps.all_capabilities():
        section = admin_kb.section_for_howto(cap.howto_doc) if cap.howto_doc else None
        documented = bool(section) and bool(section.get("body"))
        if not documented:
            undocumented_titles.append(cap.title)
    count = len(undocumented_titles)
    if count == 0:
        return []
    sample = "、".join(undocumented_titles[:3])
    reason = f"操作ナレッジベースに説明が整備されていない機能が {count} 件あります（例: {sample}）。"
    step = _make_step(
        rule_id=RULE_ASSISTANT_KB_UNDOCUMENTED,
        target_id="global",
        title="操作ナレッジベースの未整備箇所を確認する",
        reason=reason,
        target={},
    )
    return [(step, "")]


def _eval_manual_todo_unresolved(session, uid: str) -> list[tuple[NextStep, str]]:
    """TODO 可視化（manual_help_kb_design.md §4-1）: TODO 注記のため索引から

    除外されている docs/manual の節が1件以上あれば点灯する。TODO を解消すれば
    次回導出（起動時索引再構築後）で対象から自動で外れる（G1: 完了フラグを持たない）。
    """
    del session, uid
    excluded = help_manual.excluded_sections()
    count = len(excluded)
    if count == 0:
        return []
    reason = f"マニュアルの TODO 注記が残っているため索引から除外されている節が {count} 件あります。"
    step = _make_step(
        rule_id=RULE_MANUAL_TODO_UNRESOLVED,
        target_id="global",
        title="マニュアルの TODO を解消する",
        reason=reason,
        target={},
    )
    return [(step, "")]


#: 付録の付け直しの道案内で名前を挙げるトピックの上限（件数は書かない — G6）。
_APPENDIX_STALE_MAX_NAMES = 3


def _eval_course_topic_appendix_stale(session, uid: str) -> list[tuple[NextStep, str]]:
    """所有コースに、保存済みの付録がいまの根拠から作る形と違うトピックがある。

    判定は決定論・非LLM（G2）。生成時と同じ付録の組み立て（``core.lecture_studio_state``
    経由の純関数）を保存済みの本文に当て、違うトピックだけを数える。教員が付録を消した
    トピックは対象にしない。付け直して保存すれば項目は自動で消える（G1）。
    """
    from core.lecture_studio_state import topic_appendix_state

    rows = session.execute(
        sa_text(
            "SELECT id, title, data, created_at FROM learning_courses "
            "WHERE user_id = CAST(:uid AS uuid) ORDER BY created_at ASC"
        ),
        {"uid": uid},
    ).mappings().fetchall()
    out: list[tuple[NextStep, str]] = []
    for row in rows:
        data = row["data"] if isinstance(row["data"], dict) else {}
        stale_titles: list[str] = []
        for topic in iter_all_topics(data):
            if not isinstance(topic, dict):
                continue
            if topic_appendix_state(topic):
                stale_titles.append(str(topic.get("title") or "").strip() or "無題のトピック")
        if not stale_titles:
            continue
        cid = row["id"]
        title = row["title"] or cid
        names = "・".join(f"『{t}』" for t in stale_titles[:_APPENDIX_STALE_MAX_NAMES])
        if len(stale_titles) > _APPENDIX_STALE_MAX_NAMES:
            names += " など"
        step = _make_step(
            rule_id=RULE_COURSE_TOPIC_APPENDIX_STALE,
            target_id=str(cid),
            title=f"コース『{title}』のトピックの付録を付け直す",
            reason=(
                f"コース『{title}』のトピック {names} の末尾の付録は、いまの根拠から作る形と違います。"
                "原稿スタジオでトピックを開き [付録を付け直す] で作り直してから保存できます"
                "（保存すると、そのトピックの生成済み音声は作り直しになります）。"
            ),
            target={"course_id": str(cid)},
            ctx={"course_id": str(cid)},
            locate_steps_limit=1,
        )
        out.append((step, _iso(row["created_at"])))
    return out


_RULE_EVALUATORS = {
    RULE_MATERIALS_NONE: _eval_materials_none,
    RULE_MATERIALS_SHARED_AVAILABLE: _eval_materials_shared_available,
    RULE_MATERIAL_ANALYSIS_FAILED: _eval_material_analysis_failed,
    RULE_MATERIAL_NO_COURSE: _eval_material_no_course,
    RULE_COURSE_NOT_PUBLISHED: _eval_course_not_published,
    RULE_COURSE_NO_ATLAS_BINDING: _eval_course_no_atlas_binding,
    RULE_COURSE_ATLAS_BINDING_READY: _eval_course_atlas_binding_ready,
    RULE_COURSE_ATLAS_BINDING_STALE: _eval_course_atlas_binding_stale,
    RULE_COURSE_AUDIO_MISSING: _eval_course_audio_missing,
    RULE_FIGURE_UNREVIEWED_MODES: _eval_figure_unreviewed_modes,
    RULE_MATERIAL_EXPLANATIONS_SKIPPED: _eval_material_explanations_skipped,
    RULE_MATERIAL_INGEST_INCOMPLETE: _eval_material_ingest_incomplete,
    RULE_MATERIAL_ANALYSIS_LLM_FAILED: _eval_material_analysis_llm_failed,
    RULE_COURSE_DISCUSS_OPENING_UNREVIEWED: _eval_course_discuss_opening_unreviewed,
    RULE_COURSE_PREREQUISITE_UNCOVERED: _eval_course_prerequisite_uncovered,
    RULE_COURSE_DELIVERED_UNREVIEWED: _eval_course_delivered_unreviewed,
    RULE_COURSE_TOPIC_APPENDIX_STALE: _eval_course_topic_appendix_stale,
    RULE_METHOD_CARD_UNCLEAR_PENDING: _eval_method_card_unclear_pending,
    RULE_MANUAL_HELP_GAPS_PENDING: _eval_manual_help_gaps_pending,
    RULE_ASSISTANT_KB_UNDOCUMENTED: _eval_assistant_kb_undocumented,
    RULE_MANUAL_TODO_UNRESOLVED: _eval_manual_todo_unresolved,
}


# ---------------------------------------------------------------------------
# 整列・上限・却下との突合（設計 §3 の 3. / 4.、DB 非依存の純ロジック）
# ---------------------------------------------------------------------------


def finalize_next_steps(entries: list[tuple["NextStep", str]], dismissed_keys: set) -> dict:
    """severity 順・古い順に整列し、上限 `MAX_STEPS` 件で切り詰める。

    `entries` は (NextStep, sort_ts) のタプル列（sort_ts は ISO 文字列。空文字は最古扱い）。
    DB に依存しない純ロジックなので fake データで直接テストできる。
    """
    visible: list[tuple[NextStep, str]] = []
    hidden: list[tuple[NextStep, str]] = []
    for step, sort_ts in entries:
        (hidden if step.step_key in dismissed_keys else visible).append((step, sort_ts))

    def _key(entry: tuple[NextStep, str]) -> tuple:
        step, sort_ts = entry
        return (_SEVERITY_RANK.get(step.severity, len(_SEVERITY_RANK)), sort_ts)

    visible.sort(key=_key)
    hidden.sort(key=_key)
    truncated = len(visible) > MAX_STEPS
    visible = visible[:MAX_STEPS]
    return {
        "steps": [step.to_dict() for step, _ in visible],
        "hidden": [step.to_dict() for step, _ in hidden],
        "truncated": truncated,
    }


# ---------------------------------------------------------------------------
# assistant_step_dismissals ストア（G5/P4: 却下は状態遷移で保持、行削除しない）
# ---------------------------------------------------------------------------


def fetch_dismissed_keys(session, user_id: str) -> set:
    if not user_id:
        return set()
    rows = session.execute(
        sa_text(
            "SELECT step_key FROM assistant_step_dismissals "
            "WHERE user_id = CAST(:uid AS uuid) AND revoked = FALSE"
        ),
        {"uid": user_id},
    ).fetchall()
    return {r[0] for r in rows}


def dismiss_step(session, user_id: str, step_key: str) -> None:
    """却下を upsert する（既存行があれば revoked=FALSE に戻す。G5）。"""
    session.execute(
        sa_text("""
            INSERT INTO assistant_step_dismissals (id, user_id, step_key, revoked, dismissed_at)
            VALUES (gen_random_uuid(), CAST(:uid AS uuid), :step_key, FALSE, now())
            ON CONFLICT (user_id, step_key)
            DO UPDATE SET revoked = FALSE, dismissed_at = now()
        """),
        {"uid": user_id, "step_key": step_key},
    )
    session.commit()


def restore_step(session, user_id: str, step_key: str) -> bool:
    """revoked=TRUE に戻す（行削除しない, G5/P4）。"""
    result = session.execute(
        sa_text("""
            UPDATE assistant_step_dismissals SET revoked = TRUE
            WHERE user_id = CAST(:uid AS uuid) AND step_key = :step_key
        """),
        {"uid": user_id, "step_key": step_key},
    )
    session.commit()
    return (result.rowcount or 0) > 0


def is_cue_pending(session, user_id: str) -> bool:
    """初回ログイン cue の一度きりフラグ（設計 §8）。

    専用テーブルを増やさず `assistant_step_dismissals` の
    `step_key='cue:first_login'`（revoked=FALSE）行の有無で代用する。
    確認不能（DB 例外）時は呼び出し側で fail-closed（表示しない）にできるよう
    例外はそのまま送出する。
    """
    if not user_id:
        return False
    row = session.execute(
        sa_text(
            "SELECT 1 FROM assistant_step_dismissals "
            "WHERE user_id = CAST(:uid AS uuid) AND step_key = :key AND revoked = FALSE LIMIT 1"
        ),
        {"uid": user_id, "key": CUE_FIRST_LOGIN_KEY},
    ).fetchone()
    return row is None


# ---------------------------------------------------------------------------
# 公開エントリポイント（設計 §3）
# ---------------------------------------------------------------------------


#: 道案内先の操作とは別に、ルールそのものが要る権能（研究者ロール §10）。コースの状態を見る
#: ルールは、道案内先が研究者にも開いた操作（教材の追加・グラフレビュー）であっても、
#: 教える権能を持つ人にだけ評価する。
def rule_required_capability(rule_id: str) -> str:
    if str(rule_id).startswith("course."):
        return _role_policy.CAP_TEACH
    return _role_policy.CAP_RESEARCH_READ


def compute_next_steps(session, user: dict) -> dict:
    """状態から Next Steps を投影する（G1: 保存しない・毎回導出）。

    `user` は routes の current_user と同形（少なくとも "id" / "role" を持つ dict）。
    参照 capability が現在ロールで到達不能なルールは評価すらしない（G3 fail-closed）。
    返り値は `{"steps": [...], "hidden": [...], "truncated": bool}`。
    """
    user = user or {}
    uid = str(user.get("id") or "")
    role = str(user.get("role") or "")

    if not uid:
        return finalize_next_steps([], set())

    active_rules = [
        rule_id for rule_id, rule in RULE_CATALOG.items()
        if caps.can_access(rule["capability_id"], role)
        and _role_policy.has_capability(role, rule_required_capability(rule_id))
    ]
    if not active_rules:
        return finalize_next_steps([], set())

    entries: list[tuple[NextStep, str]] = []
    for rule_id in active_rules:
        entries.extend(_RULE_EVALUATORS[rule_id](session, uid))

    dismissed_keys = fetch_dismissed_keys(session, uid)
    return finalize_next_steps(entries, dismissed_keys)
