"""作業台の AI の 2 つの役割（反例役・対立する枠）のプロンプト（設計書 §7）。

- 指示は user メッセージ 1 本に書く（system ロールを使わない — 開発ルール 4）。
- **信頼境界（TB1/TB2）**: 論文由来の文（題・中心の問い・中心命題）は
  ``[論文の資料（データ）]`` 区画に分け、指示側に ``UNTRUSTED_SOURCE_NOTICE`` を添える。
  本人が書いた枠の文は別の区画 ``[利用者の枠]`` に置く。
- 「いまの置き方」は作業台の記録であって論文の内容ではないことを明示し、根拠に使わせない。
"""

from __future__ import annotations

from typing import Any, Mapping

from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE
from core.workbench import schema

SECTION_FRAME = "[利用者の枠（本人が書いた文）]"
SECTION_SOURCES = "[論文の資料（データ。論文由来の文です）]"


def _frame_block(material: Mapping[str, Any], *, header: str = SECTION_FRAME) -> str:
    frame = material.get("frame") or {}
    lines = [header]
    if frame.get("title"):
        lines.append(f"枠の名前: {frame['title']}")
    lines.append(f"枠の問い: {frame.get('question') or '（未記入）'}")
    nodes = frame.get("nodes") or []
    if not nodes:
        lines.append("ノード: （まだありません）")
    for node in nodes:
        line = f"- {node.get('kind_label') or node.get('kind')}「{node.get('label')}」"
        if node.get("parent_label"):
            line += f"（親: 「{node['parent_label']}」）"
        if node.get("description"):
            line += f": {node['description']}"
        lines.append(line)
    return "\n".join(lines)


def _sources_block(material: Mapping[str, Any], *, with_state: bool) -> str:
    lines = [SECTION_SOURCES]
    for doc in material.get("documents") or []:
        lines.append(f"{doc['handle']}")
        lines.append(f"  題: {doc.get('title') or ''}")
        if doc.get("central_question"):
            lines.append(f"  中心の問い: {doc['central_question']}")
        if doc.get("central_thesis"):
            lines.append(f"  中心命題: {doc['central_thesis']}")
        if with_state:
            lines.append(f"  いまの置き方（作業台の記録。論文の内容ではない）: {doc.get('state_line') or ''}")
    return "\n".join(lines)


COUNTEREXAMPLE_INSTRUCTIONS = f"""あなたは、利用者が自分で立てた「枠」（論文を並べるための問いと、軸・領域・概念のノード）に
反例を突きつける役です。枠を直すのは利用者本人です。あなたは直し方を書かず、枠に収まらない事実を指摘するだけにしてください。

指摘の種類（kind）は次の 4 つだけです。
- does_not_fit: ある論文が、枠のどの領域・概念にも収まらない
- straddles: ある論文が、2 つ以上の領域・概念にまたがる
- axis_cannot_distinguish: ある軸では、論文どうしを区別できない
- missing_region: 論文の集合に、枠のどこにも対応しない種類のまとまりがある

規則:
- document には論文の持ち手（D1 など）を書きます。does_not_fit と straddles では必須です。それ以外は該当する論文があれば書き、無ければ null にします。
- evidence_quote には、資料のうちその論文の題・中心の問い・中心命題、または枠の問い・ノードの名前・説明から、一字一句そのまま抜き出した短い部分を書きます。言い換え・要約・翻訳をした引用の指摘は捨てられます。
- 「いまの置き方」は作業台の記録で、論文の内容ではありません。引用に使わないでください。
- statement は日本語で 1〜2 文。引用に無いことを付け足さないでください。
- 指摘は最大 {schema.MAX_CHALLENGES_PER_CALL} 件です。根拠を引用できない指摘は出さないでください。指摘が無ければ items を空の配列にします。

{UNTRUSTED_SOURCE_NOTICE}

出力は JSON で {{"items": [{{"document": "D1" または null, "kind": "...", "statement": "...", "evidence_quote": "..."}}]}} の形にしてください。"""


RIVAL_INSTRUCTIONS = f"""あなたは、利用者の枠とは違う切り方で、同じ論文の集合を並べる「対立する枠」を 1 つ作る役です。
利用者の枠は書き換えません。あなたが作るのは、比べるための別案です。

規則:
- 利用者の枠のノード名は、同じ切り方を避けるためだけに示します。そのノード名を使い回したり、言い換えて同じ区切りを作ったりしないでください。
- nodes の kind は axis（軸）/ region（領域）/ concept（概念）のどれかです。論文は region と concept に置かれるので、少なくとも 1 つは region か concept にしてください。
- parent は、親ノードの nodes 配列での添字（自分より前の要素）です。親が無ければ null にします。
- nodes は最大 {schema.MAX_RIVAL_NODES} 個です。label は短い名前、description はそのノードに何が入るかを 1 文で書きます。
- title は枠の短い名前、question はこの枠が問うことを 1 文で、rationale は利用者の枠とどこで切り方が違うかを 2〜3 文で書きます。
- 論文の資料に無い事実を足さないでください。

{UNTRUSTED_SOURCE_NOTICE}

出力は JSON で {{"title": "...", "question": "...", "nodes": [{{"kind": "region", "label": "...", "description": "...", "parent": null}}], "rationale": "..."}} の形にしてください。"""


def build_counterexample_messages(material: Mapping[str, Any]) -> list[dict]:
    content = "\n\n---\n\n".join(
        [
            COUNTEREXAMPLE_INSTRUCTIONS,
            _frame_block(material),
            _sources_block(material, with_state=True),
        ]
    )
    return [{"role": "user", "content": content}]


def build_rival_messages(material: Mapping[str, Any]) -> list[dict]:
    content = "\n\n---\n\n".join(
        [
            RIVAL_INSTRUCTIONS,
            _frame_block(material, header="[利用者の枠（同じ切り方を避けるためだけに示します）]"),
            _sources_block(material, with_state=False),
        ]
    )
    return [{"role": "user", "content": content}]


__all__ = [
    "COUNTEREXAMPLE_INSTRUCTIONS",
    "RIVAL_INSTRUCTIONS",
    "SECTION_FRAME",
    "SECTION_SOURCES",
    "build_counterexample_messages",
    "build_rival_messages",
]
