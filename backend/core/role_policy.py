"""ロールと権能（できること）の正本 — 研究者ロール（RC層）。

設計書: ``docs/features/researcher_role_design.md``（RC1〜RC9）。

ロールは「できること」（権能）の束として**ここ 1 か所**に宣言する（RC2）。API の判定・画面の
出し分け・Admin Copilot・「次にやること」は、この表から導く。ロール名を個別に見て「研究者は
入るか」を決める表を、ほかの場所に作らない。

- 未知のロール・未知の権能は False（閉じる）。
- 順位（``role_rank``）は表から導く表示・整列用の値で、**判定には使わない**。

このモジュールは FastAPI・DB・LLM を import しない純粋な宣言である。
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# ロール（アプリ側の語彙）と DB の値
# ---------------------------------------------------------------------------

ROLE_STUDENT = "STUDENT"
ROLE_RESEARCHER = "RESEARCHER"
ROLE_TEACHER = "TEACHER"
ROLE_SYSTEM_ADMIN = "SYSTEM_ADMIN"

ROLES: tuple[str, ...] = (ROLE_STUDENT, ROLE_RESEARCHER, ROLE_TEACHER, ROLE_SYSTEM_ADMIN)

DB_ROLE_LEARNER = "learner"
DB_ROLE_RESEARCHER = "researcher"
DB_ROLE_INSTRUCTOR = "instructor"
DB_ROLE_ADMIN = "admin"

#: アプリ側のロール → ``users.role`` の値。migration の CHECK と一致させる（テストで固定）。
ROLE_TO_DB_ROLE: dict[str, str] = {
    ROLE_STUDENT: DB_ROLE_LEARNER,
    ROLE_RESEARCHER: DB_ROLE_RESEARCHER,
    ROLE_TEACHER: DB_ROLE_INSTRUCTOR,
    ROLE_SYSTEM_ADMIN: DB_ROLE_ADMIN,
}
DB_ROLE_TO_ROLE: dict[str, str] = {db: app for app, db in ROLE_TO_DB_ROLE.items()}
DB_ROLES: tuple[str, ...] = tuple(ROLE_TO_DB_ROLE.values())

#: 画面に出すロールの日本語名（JS に写さない。サーバが解決済みの名前を返す）。
ROLE_LABELS: dict[str, str] = {
    ROLE_STUDENT: "学生",
    ROLE_RESEARCHER: "研究者",
    ROLE_TEACHER: "教員",
    ROLE_SYSTEM_ADMIN: "システム管理者",
}

# ---------------------------------------------------------------------------
# 権能（閉じた語彙）
# ---------------------------------------------------------------------------

CAP_RESEARCH_READ = "research.read"
CAP_RESEARCH_WORK = "research.work"
CAP_RESEARCH_CONFIRM = "research.confirm"
CAP_SHARED_FREEZE = "shared.freeze"
CAP_TEACH = "teach"
CAP_LEARNER_INSIGHT = "learner.insight"
CAP_ACCOUNTS_STUDENTS = "accounts.students"
CAP_OPERATE = "operate"

CAPABILITIES: tuple[str, ...] = (
    CAP_RESEARCH_READ,
    CAP_RESEARCH_WORK,
    CAP_RESEARCH_CONFIRM,
    CAP_SHARED_FREEZE,
    CAP_TEACH,
    CAP_LEARNER_INSIGHT,
    CAP_ACCOUNTS_STUDENTS,
    CAP_OPERATE,
)

#: 研究の面の権能（研究者に開く面はこの 3 つのどれかで宣言する）。
RESEARCH_CAPABILITIES: frozenset[str] = frozenset(
    {CAP_RESEARCH_READ, CAP_RESEARCH_WORK, CAP_RESEARCH_CONFIRM}
)

#: 権能の日本語名（エラー文・無効の理由・画面の表示に使う。JS に写さない）。
CAPABILITY_LABELS: dict[str, str] = {
    CAP_RESEARCH_READ: "研究の面を読む",
    CAP_RESEARCH_WORK: "自分が編集できる論文で作業する",
    CAP_RESEARCH_CONFIRM: "研究の記録を確定する",
    CAP_SHARED_FREEZE: "共通の構造を凍結する",
    CAP_TEACH: "教える（コース・原稿・公開・学習者向けの説明の承認）",
    CAP_LEARNER_INSIGHT: "学習者の集約を読む",
    CAP_ACCOUNTS_STUDENTS: "学生のアカウントを扱う",
    CAP_OPERATE: "運用する",
}

#: 権能が無いときに返す事実文（誰のアカウントで行う操作かを言う）。
CAPABILITY_DENIED_TEXTS: dict[str, str] = {
    CAP_RESEARCH_READ: "この画面は研究者・教員のアカウントで開きます。",
    CAP_RESEARCH_WORK: "この操作は研究者・教員のアカウントで行います。",
    CAP_RESEARCH_CONFIRM: "この操作は研究者・教員のアカウントで行います。",
    CAP_SHARED_FREEZE: "この操作は教員のアカウントで行います。",
    CAP_TEACH: "この操作は教員のアカウントで行います。",
    CAP_LEARNER_INSIGHT: "この集約は教員のアカウントで読みます。",
    CAP_ACCOUNTS_STUDENTS: "この操作は教員のアカウントで行います。",
    CAP_OPERATE: "この操作はシステム管理者のアカウントで行います。",
}

_TEACHER_CAPABILITIES: frozenset[str] = frozenset(
    {
        CAP_RESEARCH_READ,
        CAP_RESEARCH_WORK,
        CAP_RESEARCH_CONFIRM,
        CAP_SHARED_FREEZE,
        CAP_TEACH,
        CAP_LEARNER_INSIGHT,
        CAP_ACCOUNTS_STUDENTS,
    }
)

#: ロール → 権能（設計書 §5 の表）。**この表だけが対応の正本**。
ROLE_CAPABILITIES: dict[str, frozenset[str]] = {
    ROLE_STUDENT: frozenset(),
    ROLE_RESEARCHER: RESEARCH_CAPABILITIES,
    ROLE_TEACHER: _TEACHER_CAPABILITIES,
    ROLE_SYSTEM_ADMIN: frozenset(CAPABILITIES),
}


def normalize_role(role: object) -> str:
    """ロールの文字列を大文字のアプリ語彙にそろえる（未知の値はそのまま返す。判定側で閉じる）。"""
    return str(role or "").strip().upper()


def has_capability(role: object, capability: str) -> bool:
    """``role`` が ``capability`` を持つか。未知のロール・未知の権能は False（閉じる）。"""
    if capability not in CAPABILITIES:
        return False
    return capability in ROLE_CAPABILITIES.get(normalize_role(role), frozenset())


def capabilities_for(role: object) -> list[str]:
    """``role`` が持つ権能を語彙の順で返す（未知のロールは空）。"""
    held = ROLE_CAPABILITIES.get(normalize_role(role), frozenset())
    return [cap for cap in CAPABILITIES if cap in held]


def role_label(role: object) -> str:
    """ロールの日本語名（未知のロールは空文字）。"""
    return ROLE_LABELS.get(normalize_role(role), "")


def denied_text(capability: str) -> str:
    """権能が無いときの事実文（未知の権能は教員向けの文に倒す）。"""
    return CAPABILITY_DENIED_TEXTS.get(capability, CAPABILITY_DENIED_TEXTS[CAP_TEACH])


def role_rank(role: object) -> int:
    """持っている権能の数から導く順位（表示・整列用。**判定には使わない**）。未知は -1。"""
    key = normalize_role(role)
    if key not in ROLE_CAPABILITIES:
        return -1
    return len(ROLE_CAPABILITIES[key])


def app_role_for_db_role(db_role: object) -> str:
    """``users.role`` の値 → アプリ側のロール。未知の値は学習者に倒す（既存の挙動）。"""
    return DB_ROLE_TO_ROLE.get(str(db_role or ""), ROLE_STUDENT)


def db_role_for_app_role(app_role: object) -> str:
    """アプリ側のロール → ``users.role`` の値。未知の値は ``learner`` に倒す（既存の挙動）。"""
    return ROLE_TO_DB_ROLE.get(normalize_role(app_role), DB_ROLE_LEARNER)


def roles_with(capability: str) -> tuple[str, ...]:
    """``capability`` を持つロールの一覧（宣言の順）。"""
    return tuple(role for role in ROLES if has_capability(role, capability))


def db_roles_with(capability: str) -> tuple[str, ...]:
    """``capability`` を持つロールの ``users.role`` の値（SQL の IN 句に渡す）。"""
    return tuple(ROLE_TO_DB_ROLE[role] for role in roles_with(capability))
