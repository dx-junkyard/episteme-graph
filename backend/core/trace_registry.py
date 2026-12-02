"""痕跡 kind 登録簿 — ``interest_traces.kind`` の語彙と露出宣言の**単一の真実源**。

正本設計書: ``docs/features/trace_registry_sovereignty_ledger_design.md``（Part A）。

不変条項:

- **TR1 登録簿が kind の単一の真実源** — kind の語彙・各 kind の露出宣言
  （問いの軌跡に出るか / 教員向け k-匿名集約の対象か / わたしの地図の導出対象か）は
  本モジュールに一元宣言する。**新しい kind は露出3宣言
  （``learner_trajectory`` / ``teacher_dashboard`` / ``personal_map``）なしには
  追加できない**（:class:`TraceKindSpec` の必須フィールドで構造強制）。
- **TR2 消費面はガードレールで登録簿に一致させる** — 主要消費者
  （:data:`CONSUMERS`）のソースが宣言と食い違えば
  ``backend/tests/test_trace_registry_guardrails.py`` が落ちる。
  新しい kind を足したら、B方式（denylist）の2消費者
  （``get_interest_traces`` / ``aggregate_interest_dashboard``）の除外式を
  更新しないとテストが通らない状態を作る。
- **TR3 情報を落とさない（P4継承）** — 書き込み経路が現存しない語彙
  （kind ``detour``、status ``revisited`` / ``abstracted``）は削除せず
  ``dead=True`` マークで登録簿に保持する（既存行は存在しうる）。

本モジュールは純宣言（FastAPI / sqlalchemy / LLM 非依存）。status 語彙の正本は
``api/services.py::_TRACE_STATUSES`` のまま（各 spec の ``statuses`` はその部分集合で
あることをガードレールが固定する）。日本語 status ラベルの正本は
``core/label_vocab.py::TRACE_STATUS_LABELS``。
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = [
    "ALL_TRACE_KINDS",
    "CONSUMERS",
    "DASHBOARD_EXCLUDED_KINDS",
    "MARGIN_MARK_KINDS",
    "PERSONAL_MAP_KINDS",
    "TRACE_KINDS",
    "TRAJECTORY_EXCLUDED_KINDS",
    "TraceKindSpec",
]


@dataclass(frozen=True)
class TraceKindSpec:
    """1つの kind の宣言（TR1: 露出3宣言は必須フィールド — 省略して追加できない）。"""

    kind: str
    label: str                       # 日本語系統ラベル（台帳表示の正本）
    writers: tuple[str, ...]         # 書き込み経路の記述（ドキュメンテーション）
    statuses: frozenset[str]         # この kind で使われる status 語彙（_TRACE_STATUSES の部分集合）
    learner_trajectory: bool         # 問いの軌跡（get_interest_traces）に出るか
    teacher_dashboard: bool          # aggregate_interest_dashboard（k-匿名集約）の対象になり得るか
    personal_map: bool               # わたしの地図（personal_graph 導出）の対象か
    # dashboard **以外**の教員向け k-匿名集約消費の記述（例: G層 To-Do の
    # manual.help_gaps_pending）。台帳「わたしの記録」の公表事実文は
    # ``teacher_dashboard OR teacher_aggregations 非空`` で教員向け集約の対象と
    # みなす（TR5: dashboard に出ないからといって「あなた以外には表示されません」と
    # 偽らない）。
    teacher_aggregations: tuple[str, ...] = ()
    dead: bool = False               # 書き込み経路が現存しない語彙（TR3: 削除せず保持）
    # 教材区画の右端「欄外の印」（return_door_design.md §2.3）に本人の言葉として出るか。
    # 読み手は ``core/cycle/derive.py::build_margin_marks``（GET .../cycle/margin-marks）。
    # 第 23 波 F1: 欄外の印は「問いの軌跡」の一覧を流用していたため、軌跡から除外される
    # 印（anchor_mark）が一度も出なかった。読み手ごとの母集合をこの宣言で分ける。
    margin_marks: bool = False


# 12 kind の宣言（2026-08-15 時点の実態調査の確定値 + 構造の降下路の
# ``backstage_question`` + コーパス回遊層 Phase D の ``frontier_interest`` +
# 検証シミュレーション層 v1.1 の ``verification_attempt`` + 手法のカード Phase 4 の ``card_unclear``。
# 既存 kind の露出の意味論は変えない）。宣言順は台帳
# 「わたしの記録」の系統表示順の正本でもある（dict の挿入順）。
TRACE_KINDS: dict[str, TraceKindSpec] = {
    "question": TraceKindSpec(
        kind="question",
        label="問い",
        writers=(
            "backend/api/routes/learning.py の学習チャット3経路（通常チャット / "
            "選択テキスト質問 / 要素タップ質問。services.record_interest_trace 経由）",
        ),
        statuses=frozenset({"open", "resolved", "superseded", "revisited"}),
        learner_trajectory=True,
        teacher_dashboard=True,
        personal_map=True,
        margin_marks=True,
    ),
    "backstage_question": TraceKindSpec(
        kind="backstage_question",
        label="楽屋の質問",
        writers=(
            "backend/api/routes/learning.py の学習チャット"
            "（LearningChatRequest.backstage フラグ経路。"
            "services.record_interest_trace 経由。構造の降下路 "
            "docs/features/structure_descent_design.md §4）",
        ),
        statuses=frozenset({"open", "resolved", "superseded"}),
        # SD4: 楽屋は集計に入らない。記録は本人にだけ残る（台帳・問いの軌跡には出る）。
        # 教員向け k-匿名集約・わたしの地図の対象にしない。tension worker は
        # payload_flag 方式のため kind では自動除外されず、送信側（learning.py）が
        # backstage のとき tension_hint を立てないことで除外する（§6 精査記録②）。
        learner_trajectory=True,
        teacher_dashboard=False,
        personal_map=False,
    ),
    "misconception": TraceKindSpec(
        kind="misconception",
        label="誤解の記録",
        writers=(
            "backend/api/routes/learning.py の学習チャット3経路"
            "（誤解検出時。services.record_interest_trace 経由）",
        ),
        statuses=frozenset({"open", "resolved", "superseded"}),
        learner_trajectory=True,
        teacher_dashboard=True,
        personal_map=False,
    ),
    "tension": TraceKindSpec(
        kind="tension",
        label="引っかかり",
        writers=(
            "backend/core/tension/worker.py::_insert_candidate"
            "（record_interest_trace **非経由**の意図的直INSERT — "
            "analyzed_at の同時セットが必要なため。設計書 §2.4）",
            "backend/api/routes/learning.py の atlas「気になる」",
            "services.record_learner_articulated_tension（discuss 着地の"
            "「今日の理解を自分の言葉で」）",
        ),
        statuses=frozenset({
            "candidate", "open", "articulated", "connected",
            "abstracted", "dismissed", "superseded",
        }),
        learner_trajectory=True,
        teacher_dashboard=True,
        personal_map=True,
        margin_marks=True,
    ),
    "raw": TraceKindSpec(
        kind="raw",
        label="その他の記録",
        writers=(
            "backend/api/routes/learning.py の atlas 学習パス三択",
            "services.record_interest_trace の未知 kind 縮退先"
            "（best-effort 記録の意図的挙動。設計書 §2.4）",
        ),
        statuses=frozenset({"open", "resolved", "dismissed", "articulated"}),
        learner_trajectory=True,
        teacher_dashboard=True,
        personal_map=False,
    ),
    "detour": TraceKindSpec(
        kind="detour",
        label="寄り道",
        # 書き込み経路が現存しない（集計 FILTER 句と表示ラベルのみが参照）。
        # 既存行は存在しうるため削除しない（TR3）。
        writers=(),
        statuses=frozenset({"open", "revisited"}),
        learner_trajectory=True,
        teacher_dashboard=True,
        personal_map=False,
        dead=True,
    ),
    "help_usage": TraceKindSpec(
        kind="help_usage",
        label="使い方の質問",
        writers=(
            "backend/api/routes/learning.py の3経路"
            "（typed action / pre-route / 意図分類経由の HELP ハンドラ）",
            "backend/api/routes/admin_assistant.py の3経路"
            "（support_action / ui-anchor-events / guidance 無ヒット記録）",
        ),
        statuses=frozenset({"open", "superseded"}),
        learner_trajectory=False,
        teacher_dashboard=False,
        personal_map=False,
        # dashboard には出ないが、G層 To-Do manual.help_gaps_pending が anchor 単位の
        # k-匿名レンジで教員向けに集計する（TR5: 台帳はこれを見て「匿名集計に含まれる
        # ことがあります」側の事実文を出す）。
        teacher_aggregations=(
            "backend/core/admin_assistant/next_steps.py::_eval_manual_help_gaps_pending"
            "（G層 To-Do manual.help_gaps_pending の k-匿名レンジ集計）",
        ),
    ),
    "intention": TraceKindSpec(
        kind="intention",
        # 画面の語（帰還の扉・着地画面・マニュアル）に揃える。内部の語「学習の意図」を
        # 学習者の系統見出しに出さない（第 23 波 F4）。
        label="開いた動機・持ち越した問い・書き置き",
        writers=("services.record_cycle_intention（leave_note 含む）",),
        statuses=frozenset({"open", "superseded", "dismissed"}),
        learner_trajectory=False,
        teacher_dashboard=False,
        personal_map=False,
    ),
    "anchor_mark": TraceKindSpec(
        kind="anchor_mark",
        # 画面の語（教材の「気になる」「まだ分からない」…の印）に揃える（第 23 波 F4）。
        label="教材に付けた印",
        writers=("services.record_cycle_anchor_mark",),
        statuses=frozenset({"open"}),
        learner_trajectory=False,
        teacher_dashboard=False,
        personal_map=False,
        margin_marks=True,
    ),
    "frontier_interest": TraceKindSpec(
        kind="frontier_interest",
        label="地図の端への関心",
        writers=(
            "backend/api/routes/corpus.py の「この先を知りたい」1タップ"
            "（services.record_frontier_interest 経由。コーパス回遊層 Phase D、"
            "docs/features/corpus_roaming_design.md §7）",
        ),
        # 取り消しは行削除ではなく 'dismissed' 遷移（CR8）。
        statuses=frozenset({"open", "dismissed"}),
        # 発話ではなく「端の先を知りたい」という1タップの意思表示なので
        # 「問いの軌跡」には出さない。個人の回遊履歴を教員に見せない（CR6）ため
        # dashboard の対象にもせず、地図（personal_graph）の導出にも使わない。
        learner_trajectory=False,
        teacher_dashboard=False,
        personal_map=False,
        # ただし分野×領域×輪の単位で k-匿名集約され教員に届く（CR6/§7）。
        # TR5: 台帳「わたしの記録」が「あなた以外には表示されません」と偽らないよう
        # 宣言する。
        teacher_aggregations=(
            "backend/api/services.py::aggregate_frontier_interest"
            "（GET /api/admin/discovery/frontier-interest の k-匿名レンジ集計）",
        ),
    ),
    "verification_attempt": TraceKindSpec(
        kind="verification_attempt",
        label="自分で確かめた試行",
        writers=(
            "backend/api/routes/simulation_lab.py の「動かして確かめる」実行"
            "（成功した run 1 件につき 1 行・services.record_interest_trace 経由。"
            "検証シミュレーション層 v1.1 docs/features/simulation_bridge_design.md §14 SB15）",
        ),
        statuses=frozenset({"open"}),
        # SB12 / SB15: 試行は本人のもの。発話ではないので「問いの軌跡」に出さず、教員向けの
        # 集約にも、わたしの地図の導出にも使わない（台帳「わたしの記録」には出る）。
        # payload は run_id / document_id / module_key / 段階語（agreement_level 等）と
        # shared の真偽値だけで数値を持たない。教員に見えるのは本人が「共有する」を押した
        # run そのものであって、この痕跡ではない。
        learner_trajectory=False,
        teacher_dashboard=False,
        personal_map=False,
    ),
    "card_unclear": TraceKindSpec(
        kind="card_unclear",
        label="手法のカードの「まだ分からない」",
        writers=(
            "backend/api/routes/method_cards_learning.py の「まだ分からない」1タップ"
            "（services.record_interest_trace 経由。payload はカードのキー・版・段だけで自由記述なし。"
            "手法のカード Phase 4 docs/features/method_cards_design.md §9.1）",
        ),
        # 取り消しは行削除ではなく 'dismissed' 遷移（MC9）。
        statuses=frozenset({"open", "dismissed"}),
        # 発話ではなく1タップの意思表示なので「問いの軌跡」に出さない。コース単位の
        # dashboard にも、わたしの地図の導出にも使わない（台帳「わたしの記録」には出る）。
        learner_trajectory=False,
        teacher_dashboard=False,
        personal_map=False,
        # ただしカード × 版の単位で k-匿名集約され教員に届く（MC-O2）。TR5: 台帳が
        # 「あなた以外には表示されません」と偽らないよう宣言する。
        teacher_aggregations=(
            "backend/core/method_cards/unclear.py::aggregate_unclear"
            "（GET /api/admin/method-cards/unclear-insights と G層 To-Do "
            "method_card.unclear_pending の k-匿名レンジ集計）",
        ),
    ),
}


# 導出 frozenset（消費者・ガードレールが参照する正本）。
ALL_TRACE_KINDS: frozenset[str] = frozenset(TRACE_KINDS)
TRAJECTORY_EXCLUDED_KINDS: frozenset[str] = frozenset(
    spec.kind for spec in TRACE_KINDS.values() if not spec.learner_trajectory
)
DASHBOARD_EXCLUDED_KINDS: frozenset[str] = frozenset(
    spec.kind for spec in TRACE_KINDS.values() if not spec.teacher_dashboard
)
PERSONAL_MAP_KINDS: frozenset[str] = frozenset(
    spec.kind for spec in TRACE_KINDS.values() if spec.personal_map
)
MARGIN_MARK_KINDS: frozenset[str] = frozenset(
    spec.kind for spec in TRACE_KINDS.values() if spec.margin_marks
)


# 主要消費者の宣言表（ドキュメンテーション兼テスト駆動データ。TR2）。
#
# mode:
# - "allowlist": SQL / Python の kind 許可リスト（新 kind を自動除外 — 安全）。
#   ``kinds`` の全要素がソースにクォート付きリテラルで現れることをガードレールが検査する。
# - "denylist": SQL の kind 除外リスト（新 kind のたびに手追記が必要 — 唯一の漏れ穴。
#   ``kinds`` は導出 frozenset を直接参照し、全要素の出現を検査する）。
# - "payload_flag": kind 条件なしの payload フラグ方式（``flag`` キーの逐語出現を検査）。
#
# ``function`` が None のときはモジュール全体、指定時はその関数本体
# （``tests/guardrail_helpers.extract_function_source``）を検査対象にする。
CONSUMERS: dict[str, dict] = {
    "get_interest_traces": {
        "module": "backend/api/services.py",
        "function": "get_interest_traces",
        "mode": "denylist",
        "kinds": TRAJECTORY_EXCLUDED_KINDS,
    },
    "aggregate_interest_dashboard": {
        "module": "backend/api/services.py",
        "function": "aggregate_interest_dashboard",
        "mode": "denylist",
        "kinds": DASHBOARD_EXCLUDED_KINDS,
    },
    "tension_digest": {
        "module": "backend/api/services.py",
        "function": "get_tension_digest",
        "mode": "allowlist",
        "kinds": frozenset({"tension"}),
    },
    "anchor_digest": {
        "module": "backend/api/services.py",
        "function": "get_anchor_digest",
        "mode": "allowlist",
        "kinds": frozenset({"question"}),
    },
    "personal_graph_queries": {
        "module": "backend/core/personal_graph/queries.py",
        "function": None,
        "mode": "allowlist",
        "kinds": frozenset({"tension", "question"}),
    },
    # D方式（Python 定数分岐）— queries.py が読んだ行を kind リテラル分岐で導出する
    # （設計書 §2.1 の (D)。わたしの地図のノード導出の実体）。
    "personal_graph_derive": {
        "module": "backend/core/personal_graph/derive.py",
        "function": None,
        "mode": "allowlist",
        "kinds": frozenset({"tension", "question"}),
    },
    "structure_anchor_worker": {
        "module": "backend/core/structure_anchor/worker.py",
        "function": "_fetch_pending_questions",
        "mode": "allowlist",
        "kinds": frozenset({"question"}),
    },
    "tension_worker": {
        "module": "backend/core/tension/worker.py",
        "function": None,
        "mode": "payload_flag",
        "flag": "tension_hint",
        "kinds": frozenset(),
    },
    # discuss 観測基盤 — **kind 条件なし**で payload の entry_mode='discuss' フラグ
    # だけを読む（どの kind の行でもフラグが立っていれば計測対象になる、という事実を
    # 正直に宣言する。除外の実体は送信側 routes/learning.py がフラグを焼き込まない
    # ことであり、kind による構造保証ではない — 設計書 §2.1 の (C)）。
    "discuss_observation": {
        "module": "backend/core/discuss/observation.py",
        "function": None,
        "mode": "payload_flag",
        "flag": "entry_mode",
        "kinds": frozenset(),
    },
    "naive_signal": {
        "module": "backend/core/doubt/naive_signal.py",
        "function": None,
        "mode": "allowlist",
        "kinds": frozenset({"question", "misconception", "tension"}),
    },
    "stumble": {
        "module": "backend/core/reconstruction/stumble.py",
        "function": None,
        "mode": "allowlist",
        "kinds": frozenset({"question"}),
    },
    "next_steps_help_gaps": {
        "module": "backend/core/admin_assistant/next_steps.py",
        "function": "_eval_manual_help_gaps_pending",
        "mode": "allowlist",
        "kinds": frozenset({"help_usage"}),
    },
    "bridges": {
        "module": "backend/core/personal_graph/bridges.py",
        "function": None,
        "mode": "allowlist",
        "kinds": frozenset({"tension"}),
    },
    # コーパス回遊層 Phase D — 端への関心の教員向け k-匿名集約（本 kind 専用。
    # 既存の aggregate_interest_dashboard には出さない = denylist 側で除外済み）。
    "frontier_interest_aggregate": {
        "module": "backend/api/services.py",
        "function": "aggregate_frontier_interest",
        "mode": "allowlist",
        "kinds": frozenset({"frontier_interest"}),
    },
    # 手法のカード Phase 4 — 「まだ分からない」のカード × 版の k-匿名集約（本 kind 専用。
    # 教員向け集約 API と G層 To-Do method_card.unclear_pending がこの関数を共有する）。
    "method_card_unclear_aggregate": {
        "module": "backend/core/method_cards/unclear.py",
        "function": "aggregate_unclear",
        "mode": "allowlist",
        "kinds": frozenset({"card_unclear"}),
    },
    # 欄外の印（第 23 波 F1）。母集合は登録簿の margin_marks 宣言（導出 frozenset）で、
    # 読み出し SQL（core/cycle/queries.py::fetch_margin_mark_traces）はこの集合を
    # パラメタで受ける。kind ごとの絞り込み（確定済みの問い・引き受けた引っかかり・
    # 取り消していない印）は導出関数の分岐が持つ。
    "cycle_margin_marks": {
        "module": "backend/core/cycle/derive.py",
        "function": "build_margin_marks",
        "mode": "allowlist",
        "kinds": MARGIN_MARK_KINDS,
    },
    "cycle_queries": {
        "module": "backend/core/cycle/queries.py",
        "function": None,
        "mode": "allowlist",
        "kinds": frozenset({"intention", "anchor_mark", "tension", "question"}),
    },
}
