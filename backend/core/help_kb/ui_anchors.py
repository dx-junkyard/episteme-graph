"""学習画面「？」インスペクト・モードの UI 論理アンカー表（正本）。

設計正本: ``docs/features/learning_ui_inspect_hover_design.md`` §5.2 / §9-2/3。

トップバーの「？」（インスペクト・モード）を ON にした状態で UI 部品（教材の中身では
なくシステムの部品）にホバーしたときに出す、マニュアル節ツールチップの参照表。
値は必ず ``docs/manual/student/`` に実在する節だけを指す（audience 越境は構造的に
禁止 — teacher/system_admin ディレクトリは一切参照しない。IH1/IH9）。

対応する節がまだ無い（＝マニュアルがまだこの UI 要素を説明していない）論理アンカーは
このマップに **入れない**。未整備の発見は捏造で埋めず、no_hit 経路
（§5.3/§8、``routes/learning.py`` の ``ui-anchor-events`` / ``_usage_help_response``）に
委ね、G層 ``manual.help_gaps_pending`` の需要側計器にそのまま流す（副産物として
「未整備アンカーの発見」が自動で改善ループに乗る）。

FastAPI を import しない（core 層の規約）。
"""

from __future__ import annotations

from typing import Optional

from . import manual as _manual

# ---------------------------------------------------------------------------
# 候補アンカーID全集合（マップ済み + 未整備）。
#
# ``UI_ANCHORS`` のキーだけでは「マップ済みのみ」になってしまい、まだ節が無い
# アンカーへの no_hit 記録（§5.4）を「未知のアンカーID」として弾いてしまう。
# ``routes/learning.py`` の ``POST /help/ui-anchor-events`` はこの全集合に対して
# 検証し、既知の UI 部品からの記録であることだけを確認する（内容の有無は
# ``UI_ANCHORS``/``resolve_ui_anchors`` が別途判定する）。
# ---------------------------------------------------------------------------
KNOWN_UI_ANCHOR_IDS: frozenset[str] = frozenset(
    {
        "sidebar.mode-sequential",
        "sidebar.mode-discuss",
        "sidebar.course-tree",
        "material.next-topic",
        "material.lecture-toggle",
        "composer.input",
        "composer.send",
        "composer.voice",
        "topbar.inspect",
        "topbar.profile-name",
        "topbar.atlas",
        "topbar.my-map",
        "rightpanel.tab-context",
        "rightpanel.tab-progress",
        "rightpanel.tab-sources",
        "rightpanel.clear-history",
        "discuss.scope-toggle",
        "discuss.end",
        # 知識ランドスケープ（docs/features/knowledge_landscape_design.md §10.2）:
        # 出典タブの「分野の中の位置づけ」セクション。
        "sources.paper-placement",
        # 理解サイクル Phase 1（docs/features/understanding_cycle_design.md §5.4）:
        # 教材区画フッタの常設アンカー4ボタン。
        "material.quick-anchor",
        # 主権台帳 v1（docs/features/trace_registry_sovereignty_ledger_design.md §3.4）:
        # トップバーの「わたしの記録」ボタン。
        "topbar.my-records",
        # 作業台（docs/features/workbench_design.md §8）: トップバーの「作業台」リンク（別ページを開く）。
        "topbar.workbench",
        # 帰還の扉（docs/features/return_door_design.md §2.1）:
        # コースビュー最上部の再入口インレイ（書き置き・持ち越しの問い・確定した引っかかり）。
        "material.return-door",
        # 構造の降下路（docs/features/structure_descent_design.md §3/§4）:
        # 要素文脈パネル内の「降下路」枠（足場ダイヤル・楽屋への入口）。
        "material.descent-ladder",
        # 確認問題モーダルの選択肢（docs/features/learning.md の確認問題フロー）:
        # 「AIと議論して理解を深める」「今回は確認せず次へ進む」の2ボタン。
        "check.discuss",
        "check.skip",
        # 学習チャットの入口統合（docs/features/learning_chat_entry_unification_design.md §6）:
        # 回答の下に出る様相の 1 行（推定で答えたときだけ）と「ふつうの質問として聞き直す」。
        "chat.stance-chip",
        # コーパス回遊層（docs/features/corpus_roaming_design.md §4.2）:
        # サイドバー最上部の常設入口「🌊 論文の海」（コース未選択でも押せる）。
        "sidebar.corpus-sea",
        # 紹介の枠（docs/features/reading_path_design.md §6）: 「論文の海」の直下の
        # 「📚 紹介された読む順」（押したときだけ開く読み取り専用のモーダル）。
        "sidebar.reading-paths",
        # 推定の糸（docs/features/atlas_relation_edges_design.md §6）:
        # 分野の地図オーバーレイ（コースレベル）の「推定の糸」トグル。既定オフ。
        "atlas.relation-threads",
        # レクチャー再生バーの「短く聴く」トグル（是正 F3 / 六つのレンズ 提案1）。既定 OFF。
        # サーバ側の自動省略は撤去済みで、畳むのは本人のこの操作だけ。
        "material.lecture-condensed",
        # 誤解メモの3択（是正 F5 / 六つのレンズ 提案3）。右パネル「コンテキスト」タブの
        # 「AI が訂正を提案した箇所（未確認）」カードの操作行。
        "rightpanel.misconception-review",
        # 記号の「直前の定義」（docs/features/concept_registry_design.md §7 / P3-5）:
        # 教材の数式の中の記号をタップしたときに出るポップオーバー。
        "material.symbol-lookup",
        # 動かして確かめる（docs/features/simulation_bridge_design.md §14.4 / v1.1）:
        # 教材区画の「🧪 動かして確かめる」ボタンと、開いたパネル（本人の試行のみ）。
        "material.simulation-lab",
        # 論文の図解（docs/features/paper_visual_explainer_design.md §10.2）:
        # discuss の開幕の「図で見る」区画と、その中の「▶ 音声解説つきで再生」ボタン。
        "discuss.visual-plates",
        "discuss.visual-plates-play",
        # 音声解説つきの動画（paper_visual_explainer_design.md §17.5）: 「図で見る」の中の「🎬 動画で見る」。
        "discuss.visual-video-play",
        # 手法のカード Phase 4（method_cards_design.md §8.2 / §9 / §13）: 降下路の操作のラベルから開くカードと、
        # カードの下の「まだ分からない」（3 つの出口・取り消しを含む）。担体は app.js と method-card.js。
        "material.method-card",
        "material.method-card-unclear",
        # 攻略の型のライブラリ Phase 3（attack_pattern_library_design.md §11）: discuss の開幕の
        # 「この論文の攻め方」区画（教員が確定した読み取りだけ・既定は閉じている）と、精読モードの予想の欄。
        "discuss.attack-storyline",
        "discuss.attack-predict",
    }
)

# ---------------------------------------------------------------------------
# 論理アンカーID -> "student/<file>.md#<anchor>"。
#
# docs/manual/student/02-student.md に実在する節にのみマップする。2026-07-26 に
# 学習UI再編（learning_ui_inspect_hover_design.md）に追随してマニュアルへ6節を
# 追記し、KNOWN_UI_ANCHOR_IDS の全17種がここにマップ済みになった。2026-08-04 に
# 知識ランドスケープ（knowledge_landscape_design.md §10.2）の
# sources.paper-placement を追加し、全18種がマップ済みの状態を保っている。
# 2026-08-13 に理解サイクル Phase 1（understanding_cycle_design.md §5.4）の
# material.quick-anchor を追加し、全19種がマップ済み。
# 2026-08-15 に主権台帳 v1（trace_registry_sovereignty_ledger_design.md §3.4）の
# topbar.my-records を追加し、全20種がマップ済み。
# 2026-08-15 に帰還の扉（return_door_design.md §2.1）の material.return-door を追加し、
# 全21種がマップ済み。
# 2026-08-15 に構造の降下路（structure_descent_design.md §3/§4）の
# material.descent-ladder を追加し、全22種がマップ済み。
# 2026-08-22 に確認問題モーダルの選択肢2ボタン（check.discuss / check.skip）を
# 追加し、全24種がマップ済み。
# 2026-08-27 にコーパス回遊層（corpus_roaming_design.md §4.2）の sidebar.corpus-sea
# （サイドバー最上部の「🌊 論文の海」）を追加し、全25種がマップ済み。
# 2026-08-29 に推定の糸（atlas_relation_edges_design.md §6）の atlas.relation-threads
# （分野の地図オーバーレイの「推定の糸」トグル）を追加し、全26種がマップ済み。
# 2026-09-10 に是正 F3（六つのレンズ 提案1・レクチャー沈黙適応の撤去）の
# material.lecture-condensed（再生バーの「短く聴く」トグル）を追加した。
# 2026-09-10 に是正 F5（六つのレンズ 提案3・誤解メモの候補化）の
# rightpanel.misconception-review（誤解メモ候補の3択）を追加した。
# 2026-09-12 に学習チャットの入口統合 Phase 1
# （learning_chat_entry_unification_design.md §6）の chat.stance-chip
# （様相の 1 行と「ふつうの質問として聞き直す」）を追加した。
# 件数の正本は KNOWN_UI_ANCHOR_IDS と test_help_ui_anchors.py（ここには書き写さない）。
# check.discuss / check.skip の両者は「確認問題の選択肢」を1つの節で
# 並べて説明しているため、同じ参照先を指す。
# sidebar.mode-sequential / sidebar.mode-discuss は「順番に学ぶ」「この論文と
# 議論する」の二枚看板を1つの節で等重に説明しているため、同じ参照先を指す
# （composer.input / composer.send が同じ #ai-chat を指すのと同じパターン）。
# ---------------------------------------------------------------------------
UI_ANCHORS: dict[str, str] = {
    # 左サイドバー（学習パス＝章→トピックのツリー構造）の説明。
    "sidebar.course-tree": "student/02-student.md#screen-overview",
    # 「次のトピックへ進める」条件（理解度チェックの合格）を説明する節。
    "material.next-topic": "student/02-student.md#comprehension-check",
    # 教材ヘッダーの「📖 読む | 🎙 講義」切替（インタラクティブ・レクチャー）。
    "material.lecture-toggle": "student/02-student.md#interactive-lecture",
    # チャット入力欄（AIチャットで質問する、の手順1）。
    "composer.input": "student/02-student.md#ai-chat",
    # 「送信」ボタン / Enter 送信（同節の手順2）。
    "composer.send": "student/02-student.md#ai-chat",
    # 「🎤 音声で話す」ボタン＝ハンズフリー音声会話。
    "composer.voice": "student/02-student.md#voice-mode",
    # 「地図」ボタン＝分野の地図。
    "topbar.atlas": "student/02-student.md#field-atlas",
    # 「わたしの地図」ボタン。
    "topbar.my-map": "student/02-student.md#personal-map",
    # 「❓ 使い方」ボタン＝インスペクト・モードの ON/OFF。
    "topbar.inspect": "student/02-student.md#inspect-mode",
    # 「👤 名前」ボタン＝人に見せる名前の登録（IK-1007）。
    "topbar.profile-name": "student/02-student.md#profile-name",
    # 右パネル Context タブ＝前提知識・誤解メモ・寄り道からの復帰導線の節。
    "rightpanel.tab-context": "student/02-student.md#context-tab",
    # 右パネル Progress タブ＝学習の現在地・問いの軌跡・学習サマリの節
    # （違和感ダイジェストのカードもこのタブに出る）。
    "rightpanel.tab-progress": "student/02-student.md#progress-tab",
    # 右パネル Sources タブ＝出典タブとして明示されている節。
    "rightpanel.tab-sources": "student/02-student.md#answer-origin-badge",
    # 「▸ このトピックの操作」内の「質疑応答履歴を削除」ボタン。
    "rightpanel.clear-history": "student/02-student.md#clear-chat-history",
    # サイドバー最上部の二枚看板（「順番に学ぶ」「この論文と議論する」）。
    "sidebar.mode-sequential": "student/02-student.md#learning-mode",
    "sidebar.mode-discuss": "student/02-student.md#learning-mode",
    # discuss モードのスコープ切替（このコースのソース論文 / 閲覧できる周辺資料まで）。
    "discuss.scope-toggle": "student/02-student.md#discuss-scope-toggle",
    # discuss モードの「議論を終える」ボタン。
    "discuss.end": "student/02-student.md#discuss-end",
    # 出典タブの「分野の中の位置づけ」（知識ランドスケープ・論文の位置づけ）。
    "sources.paper-placement": "student/02-student.md#paper-placement",
    # 教材区画フッタの常設アンカー4ボタン（理解サイクル Phase 1・§5.4）。
    "material.quick-anchor": "student/02-student.md#quick-anchor",
    # 「わたしの記録」ボタン＝主権台帳 v1（本人の全痕跡の一覧と持ち出し）。
    "topbar.my-records": "student/02-student.md#my-records",
    # 「作業台」リンク＝自分の枠と部品を立てて論文にぶつける別ページ（workbench_design.md §8）。
    "topbar.workbench": "student/02-student.md#workbench",
    # 帰還の扉＝コースビュー最上部の再入口インレイ（書き置き・欄外の印の説明節）。
    "material.return-door": "student/02-student.md#return-door",
    # 構造の降下路＝要素文脈パネル内の「降下路」枠（段階ヒント・楽屋）。
    "material.descent-ladder": "student/02-student.md#descent-ladder",
    # 確認問題モーダルの「AIと議論して理解を深める」「今回は確認せず次へ進む」。
    "check.discuss": "student/02-student.md#check-options",
    "check.skip": "student/02-student.md#check-options",
    # サイドバー最上部の「🌊 論文の海」＝コースの外から論文を見わたす入口。
    "sidebar.corpus-sea": "student/02-student.md#corpus-sea",
    # 「📚 紹介された読む順」＝指導者が宛てた読む順の読み口（reading_path_design.md §6）。
    "sidebar.reading-paths": "student/02-student.md#reading-paths",
    # 分野の地図（コースレベル）の「推定の糸」トグル＝確定前の関係の点線表示。
    "atlas.relation-threads": "student/02-student.md#relation-threads",
    # レクチャー再生バーの「短く聴く」トグル＝前に触れた箇所を畳む（消さずに畳む）。
    "material.lecture-condensed": "student/02-student.md#lecture-condensed",
    # 誤解メモの3択＝AI が訂正を提案した箇所を、本人が確定 / 却下する操作行。
    "rightpanel.misconception-review": "student/02-student.md#misconception-review",
    # 回答の下の様相の 1 行と「ふつうの質問として聞き直す」（入口統合 Phase 1）。
    "chat.stance-chip": "student/02-student.md#stance-chip",
    # 数式の中の記号をタップして「直前の定義」を見る（概念レジストリ P3-5）。
    "material.symbol-lookup": "student/02-student.md#symbol-lookup",
    # 理論モジュールをコードにして予想を書いてから動かす（検証シミュレーション v1.1）。
    "material.simulation-lab": "student/02-student.md#simulation-lab",
    # discuss の開幕の「図で見る」区画（教員が確認した図解）と、スライド再生の入口。
    "discuss.visual-plates": "student/02-student.md#visual-plates",
    "discuss.visual-plates-play": "student/02-student.md#visual-plates-play",
    # 教員が確認した図だけでできた音声解説つきの動画を全画面で見る。
    "discuss.visual-video-play": "student/02-student.md#visual-video-play",
    # 手法のカード（降下路の操作のラベルから開く・本人が押したときだけ）。
    "material.method-card": "student/02-student.md#method-card",
    # カードの下の「まだ分からない」と、押した後の 3 つの出口・取り消し。
    "material.method-card-unclear": "student/02-student.md#method-card-unclear",
    # discuss の開幕の「この論文の攻め方」（教員が確定した攻略の読み取り）。
    "discuss.attack-storyline": "student/02-student.md#attack-storyline",
    # 精読モードのときだけ出る「予想してから見る」（選んだ予想は保存しない）。
    "discuss.attack-predict": "student/02-student.md#attack-storyline-predict",
}


def _split_ref(ref: str) -> tuple[str, str, str]:
    """``"student/<file>.md#<anchor>"`` を ``(audience, file, anchor)`` に分解する。"""
    audience, _, rest = (ref or "").partition("/")
    file, _, anchor = rest.partition("#")
    return audience, file, anchor


def split_manual_ref(ref: str) -> tuple[str, str]:
    """``"student/<file>.md#<anchor>"`` から audience を除いた ``(file, anchor)`` を返す。

    ``routes/learning.py`` の usage_help ハンドラが、直接解決した UI アンカーの内容から
    ``manual_citations``（file/anchor/title）を組み立てるために使う。
    """
    _audience, file, anchor = _split_ref(ref)
    return file, anchor


def resolve_ui_anchors() -> dict[str, dict]:
    """``UI_ANCHORS`` の各アンカーを student 索引で解決する。

    解決できない（ファイル/アンカーが実在しない、または ``student/`` 以外を指す不正な
    マッピング）ものは結果に含めない（fail-open。起動時 validator
    （``check_ui_anchor_mappings``）が別途違反として検出する）。

    Returns:
        ``{anchor_id: {"title": .., "body": .., "manual_anchor": ..}}``。
        student audience の節のみを参照する（audience 越境は構造的に禁止 IH1/IH9）。
    """
    idx, _excluded = _manual._student_index()
    out: dict[str, dict] = {}
    for anchor_id, ref in UI_ANCHORS.items():
        audience, file, anchor = _split_ref(ref)
        if audience != "student":
            continue
        sec = idx.get(f"{file}#{anchor}")
        if sec is None:
            continue
        out[anchor_id] = {
            "title": sec.get("title", ""),
            "body": sec.get("body", ""),
            "manual_anchor": ref,
        }
    return out


def resolve_ui_anchor(anchor_id: str) -> Optional[dict]:
    """単一の UI アンカーを解決する（usage_help ハンドラの ui_anchor 優先解決用）。

    ``UI_ANCHORS`` に無い、または解決できないアンカーIDは ``None``
    （呼び出し側は従来の keyword 検索へフォールバックする、設計 §9-1）。
    """
    if anchor_id not in UI_ANCHORS:
        return None
    return resolve_ui_anchors().get(anchor_id)
