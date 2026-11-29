"""同一性候補の自動生成（概念レジストリ P3-6・§6.2）— パイプラインステージ本体。

設計正本: ``docs/features/concept_registry_design.md`` §6.2（不変条項 KR1〜KR10 は §2）。

対象は当該 document の **親 component**（``theory_components_live`` のうち
``parent_agent_component_id IS NULL``。子の機械名は対象外 — K-8）。3 つの導出を順に
かけ（① → ② → ②b → ③）、先に当たった経路で確定する（同じ component に 2 種類の候補を作らない）:

1. **既存 entry への語彙一致** — ``normalize_label(component.name)`` が確定済み
   エントリのラベル（``name`` / ``alternate`` / ``hidden``）と一致 → 同一性リンク候補
   （``lexical_match``）。
2. **他 document の component との語彙一致** — 他 document の live 親 component と
   正規化名が一致し、**どちらも entry に結ばれていない** → candidate entry 1 行 +
   同一性リンク候補 2 本（``lexical_match``）。
2b. **同じ論文の別の版の部品との材料の一致**（IK-0919）— 先に文書単位で「同じ論文の
   別の版」（``documents`` の arXiv ID（``source_url`` → ``filename`` → ``source_path``）の
   一致、または題名の正規化一致。正規化は ``core/paper_discovery/schema.py`` の正本）を
   解き、その版の live 親 component のうち、根拠の式（``knowledge_equations_live`` の
   正規化 LaTeX）か根拠の主張（``theory_claims_live`` の正規化本文）を共有するもの →
   candidate entry + 同一性リンク候補 2 本（``lexical_match``）。**名前を使わない**
   （TeX 版と PDF 版で LLM が別の名前を付けても当たる）。
3. **chunk-proxy ベクトル近傍** — 親 component の代表チャンク（``primary_chunk_id`` →
   ``source_chunks`` → 根拠の主張の ``chunk_id`` の順・上限
   :data:`IDENTITY_CHUNK_PROXY_MAX_ORIGINS`。IK-0919 で主張経由を追加）の
   ``chunks.embedding`` を代表ベクトルとし、``chunks`` の pgvector 近傍（他 document・
   上位 :data:`core.library.schema.IDENTITY_CHUNK_TOPK`）で
   :data:`core.library.schema.IDENTITY_CHUNK_PROXY_THRESHOLD` 以上のチャンクを
   同じ 3 経路のどれかに持つ他 document の live 親 component を**探す範囲として絞り**、
   そのうち根拠の式の骨格が一致するもの（``core/library/equation_skeleton.py``）だけを
   candidate entry + 同一性リンク候補 2 本（``skeleton_match``）にする。**本文の近さだけでは
   候補を作らない**（CL4・``shared_library_vision_design.md`` §4.2・2026-11-21。それ以前に
   近さだけで立った ``vector_similarity`` の候補は消さず、一覧の既定から外す）。

規則 ⑦（式の骨格の一致・``shared_library_vision_design.md`` §4.3）: 当該 document の live な式と
他 document の live な式の骨格が一致したら（自明な骨格と同じ論文の別の版を除く）、式の
エントリ（``entry_type='equation'``・``candidate_key = cand|eq|{骨格のハッシュ}``・仮の名前）+
同一性リンク候補（``instance_element_type='equation'``・``skeleton_match``）。上限は
``IDENTITY_EQUATION_CANDIDATES_MAX_PER_DOCUMENT``（別枠）。

**同じ論文の別の版どうしには規則 ③ を当てない**（IK-0980・オーナー判断・2026-10-27）。2 版の
本文はほぼ同じなので、文の近さは「同じ文の近くにある別の部品」を指し、同一性の材料にならない。
別の版の部品は規則 ②b だけで対にし、②b の理由には一致した材料（式の表示ラベル・主張の冒頭）を
書き、リンクの ``evidence`` に ``basis = same_paper_version`` を残す（IK-0981）。以前の規則で
立った未決の chunk-proxy 候補だけを持つ部品は、段の再実行で ②b にかけ直す（旧候補は消さない =
KR7。新しい対は ``candidate_key`` に接尾辞を付けた別のエントリに置く）。

規則 ⑥（記号 → 概念・IK-0983）: ``core/library/symbol_concepts.py``。記号の定義の文に確定済み
エントリの名前・別名が語として現れたら、記号から当該エントリへの candidate リンク
（``lexical_match``）。entry は作らない。

規則 ④（主張の概念接地・``claim_concept_grounding_design.md`` §7）: 当該 document の
``theory_claims_live`` のうち ``concepts`` 要素に ``entry_id`` を持つ行 → その主張
（``theory_claim``・DB UUID）から当該エントリへの同一性リンク候補。``entry`` は**作らない**
（既に確定済みのエントリを指しているため）。上限は規則 ①〜③ と**合算**で、
``mapping_justification`` は接地が記録した値（``lexical_match`` / ``llm_candidate``）を
そのまま使う。

規則 ⑤（構造の一致・``theory_module_layer_design.md`` §13.8）: 当該 document の
``knowledge_theory_modules_live`` の外枠行のうち、現在の規則の版で候補の対象
（``identity_eligible``）と判定され、かつ保存された成員 step からも下限を満たす行について、
他 document の live 外枠行と**構造の指紋が完全一致**したら、構造エントリ（``candidate_key =
cand|tm|sha256(指紋)[:32]``・``domain_key='unassigned'``）1 行 + 同一性リンク候補
（``instance_element_type='theory_module'``・``structural_match``）を作る。上限は
``IDENTITY_MODULE_CANDIDATES_MAX_PER_DOCUMENT``（規則 ①〜④ とは**別枠**）で、取りこぼしは
``coverage_modules``。エントリの ``name`` / リンクの ``reason`` は工程の型の訳語と固定文
だけで組み、論文の中身を入れない（TM15）。指紋は ``candidate_key`` の digest にしか現れない
（TM12）。

不変条項の写像:

- **KR5 決定論・embedding 呼び出しゼロ** — 代表ベクトルは**保存済み** ``chunks.embedding``
  をそのまま使う（W層 cross_corpus と同じ下地だが、あちらの「クエリ文を埋め込む」段は
  通らない）。本モジュールは ``core.llm`` を import しない。
- **KR2 確定は人間** — 書き込みは ``review_status='candidate'`` のエントリ行と
  ``status='candidate'`` の同一性リンク行、および AI 提案層である
  ``theory_components.duplicate_candidates`` だけ。
- **KR6 数値を見せない** — cosine は ``element_identity_links.confidence``（DB 列）までで、
  ``duplicate_candidates`` にも戻り値の事実にも載せない。
- **KR7 情報を落とさない** — ``DELETE FROM`` は無い。``dismissed`` の候補エントリ
  （同じ ``candidate_key``）は再提案しない。既存の同一性リンクは
  ``create_candidate`` が上書きせずそのまま返す（P4）。
- **KO5 読み手は live ビュー** — 基表 ``theory_components`` は FROM / JOIN しない。
  唯一の基表 UPDATE は ``persistence.set_duplicate_candidates`` に置く。

本モジュールは FastAPI を import しない（開発ルール2 / core/ 共通ルール）。
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from sqlalchemy import text as sa_text

from core.config import get_settings
from core.deliberation import identity_links as _identity_links
from core.deliberation.schema import (
    ELEMENT_THEORY_CLAIM,
    ELEMENT_THEORY_COMPONENT,
    ELEMENT_THEORY_MODULE,
    SCOPE_DOCUMENT,
    ElementRef,
)
from core.paper_discovery import corpus as _corpus
from core.postgres import get_session

from . import equation_groups as _equation_groups
from . import registry, schema
from . import store as library_store

logger = logging.getLogger(__name__)


@contextmanager
def _session_scope(session: Any = None) -> Iterator[Any]:
    """``session`` が渡されればそのまま使い、渡されなければ自前で開閉する。

    パイプラインステージからは ``session=None`` で呼ばれる（自前トランザクション）。
    """
    if session is not None:
        yield session
        return
    own = get_session()
    try:
        yield own
        own.commit()
    except Exception:
        own.rollback()
        raise
    finally:
        own.close()


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _element_ref(component_id: str, document_id: str) -> ElementRef:
    """component の ElementRef を **dataclass 直組み**で作る。

    ``core.deliberation.refs.resolve`` は要素の実在確認のために DB 往復を 1 件ずつ
    行う。ここでは直前に ``theory_components_live`` から読んだ行そのものを渡すので、
    実在は既に確かめられており、件数ぶんの往復は純粋な重複になる（1 document あたり
    親 component 数 × 2 クエリ）。``validate()`` は呼んで形の不変条項だけは守る。
    """
    ref = ElementRef(
        scope=SCOPE_DOCUMENT,
        element_type=ELEMENT_THEORY_COMPONENT,
        element_id=str(component_id),
        document_id=str(document_id),
    )
    ref.validate()
    return ref


# ---------------------------------------------------------------------------
# 読み出し（live ビュー・保存済みベクトルのみ）
# ---------------------------------------------------------------------------

_PARENT_COMPONENT_COLUMNS = """
    id::text, document_id::text, name, component_type,
    primary_chunk_id::text, source_chunks,
    evidence_claims, linked_claim_ids, inputs, outputs, linked_equation_ids
"""


def _row_at(row: Any, index: int) -> Any:
    """行の ``index`` 番目（短い行 = 列を足す前の形の行は ``None``）。"""
    try:
        return row[index] if len(row) > index else None
    except TypeError:
        return None


def _row_to_component(row: Any) -> dict:
    return {
        "id": str(row[0]),
        "document_id": str(row[1] or ""),
        "name": str(row[2] or ""),
        "component_type": str(row[3] or ""),
        "primary_chunk_id": str(row[4] or ""),
        "source_chunks": schema.as_list(row[5]),
        # IK-0919: 部品の根拠の主張・式（名前によらない照合の材料）。
        "evidence_claims": schema.as_list(_row_at(row, 6)),
        "linked_claim_ids": schema.as_list(_row_at(row, 7)),
        "inputs": schema.as_list(_row_at(row, 8)),
        "outputs": schema.as_list(_row_at(row, 9)),
        "linked_equation_ids": schema.as_list(_row_at(row, 10)),
    }


def load_parent_components(session: Any, document_id: str) -> list[dict]:
    """当該 document の live 親 component（``parent_agent_component_id IS NULL``）。"""
    rows = session.execute(
        sa_text(
            f"""
            SELECT {_PARENT_COMPONENT_COLUMNS}
              FROM theory_components_live
             WHERE document_id = CAST(:document_id AS uuid)
               AND parent_agent_component_id IS NULL
             ORDER BY created_at, id
            """
        ),
        {"document_id": document_id},
    ).fetchall()
    return [_row_to_component(row) for row in rows]


def load_other_parent_components(session: Any, document_id: str) -> list[dict]:
    """他 document の live 親 component（語彙一致・chunk-proxy の照合対象）。"""
    rows = session.execute(
        sa_text(
            f"""
            SELECT {_PARENT_COMPONENT_COLUMNS}
              FROM theory_components_live
             WHERE document_id <> CAST(:document_id AS uuid)
               AND parent_agent_component_id IS NULL
               AND btrim(name) <> ''
             ORDER BY document_id, created_at, id
            """
        ),
        {"document_id": document_id},
    ).fetchall()
    return [_row_to_component(row) for row in rows]


def _load_confirmed_entry_keys(session: Any) -> tuple[dict[str, dict], dict[str, list[str]]]:
    """``({entry_id: entry}, {normalized_label: [entry_id, ...]})``（確定・公開中のみ）。"""
    rows = session.execute(
        sa_text(
            """
            SELECT id::text, domain_key, entry_type, name
              FROM library_entries
             WHERE status = :active AND review_status = :confirmed
             ORDER BY domain_key, name, id
            """
        ),
        {
            "active": schema.STATUS_ACTIVE,
            "confirmed": schema.REVIEW_STATUS_CONFIRMED,
        },
    ).fetchall()
    entries = {
        str(row[0]): {
            "id": str(row[0]),
            "domain_key": str(row[1] or ""),
            "entry_type": str(row[2] or ""),
            "name": str(row[3] or ""),
        }
        for row in rows
    }
    labels_by_entry = registry.labels_for_entries(
        list(entries), include_hidden=True, session=session
    )
    index: dict[str, list[str]] = {}
    for entry_id, entry in entries.items():
        keys = {schema.normalize_label(entry["name"])}
        for label in labels_by_entry.get(entry_id) or ():
            normalized = _clean(label.get("normalized_label")) or schema.normalize_label(
                label.get("label") or ""
            )
            if normalized:
                keys.add(normalized)
        for key in keys:
            if key:
                index.setdefault(key, []).append(entry_id)
    return entries, index


_GROUNDED_CLAIM_SQL = """
    SELECT id::text, text, concepts
      FROM theory_claims_live
     WHERE document_id = CAST(:document_id AS uuid)
       AND concepts IS NOT NULL
       AND jsonb_typeof(concepts) = 'array'
       AND jsonb_array_length(concepts) > 0
     ORDER BY created_at, id
"""


def load_grounded_claims(session: Any, document_id: str) -> list[dict]:
    """当該 document の live claim のうち ``concepts`` を持つ行（規則 ④ の母集合）。

    読むのは live ビューだけ（KO5: 基表 ``theory_claims`` は FROM しない）。
    """
    rows = session.execute(
        sa_text(_GROUNDED_CLAIM_SQL), {"document_id": document_id}
    ).fetchall()
    out: list[dict] = []
    for row in rows:
        out.append(
            {
                "id": str(row[0]),
                "text": str(row[1] or ""),
                "concepts": schema.as_list(row[2]),
            }
        )
    return out


def _linked_claim_pairs(session: Any) -> set[tuple[str, str]]:
    """既にリンク（状態を問わず）がある ``(claim_id, entry_id)`` の組。

    状態を問わないのは、却下された組を毎回作り直さないため（KR7 / 既存規律）。
    """
    rows = session.execute(
        sa_text(
            """
            SELECT instance_element_id, shared_part_id::text
              FROM element_identity_links
             WHERE instance_element_type = :element_type
            """
        ),
        {"element_type": ELEMENT_THEORY_CLAIM},
    ).fetchall()
    return {(str(row[0]), str(row[1])) for row in rows}


def _linked_component_ids(session: Any, component_ids: list[str]) -> set[str]:
    """既に同一性リンク（状態を問わず）を持つ component の id 集合。

    状態を問わないのは、却下（``rejected``）された組を毎回作り直さないため（KR7）。
    """
    keys = [cid for cid in component_ids if cid]
    if not keys:
        return set()
    rows = session.execute(
        sa_text(
            """
            SELECT DISTINCT instance_element_id
              FROM element_identity_links
             WHERE instance_element_type = :element_type
               AND instance_element_id = ANY(:ids)
            """
        ),
        {"element_type": ELEMENT_THEORY_COMPONENT, "ids": keys},
    ).fetchall()
    return {str(row[0]) for row in rows}


def _undecided_proxy_only_component_ids(session: Any, component_ids: list[str]) -> set[str]:
    """同一性リンクが「未決の文の近さ（chunk-proxy）の候補」だけの component の id 集合。

    IK-0980: 規則 ③ が同じ論文の別の版どうしで立てた誤った候補は消さない（KR7）が、
    それがあるせいで段の再実行で規則 ②b が走らないと作り直せない。人が判断した行
    （確定・却下・取り消し）や他の規則の行を 1 本でも持つ部品は含めない（判断を上書きしない）。
    """
    keys = [cid for cid in component_ids if cid]
    if not keys:
        return set()
    try:
        rows = session.execute(
            sa_text(
                """
                SELECT instance_element_id
                  FROM element_identity_links
                 WHERE instance_element_type = :element_type
                   AND instance_element_id = ANY(:ids)
                 GROUP BY instance_element_id
                HAVING bool_and(status = 'candidate'
                                AND mapping_justification = :vector)
                """
            ),
            {
                "element_type": ELEMENT_THEORY_COMPONENT,
                "ids": keys,
                "vector": schema.JUSTIFICATION_VECTOR,
            },
        ).fetchall()
    except Exception:  # noqa: BLE001 — 判定できなければ従来どおり「結ばれている」とみなす
        logger.warning("undecided proxy link lookup failed (non-fatal)", exc_info=True)
        return set()
    return {str(row[0]) for row in rows}


_CHUNK_NEIGHBOR_SQL = """
    WITH q AS (
        SELECT embedding FROM chunks WHERE id = CAST(:chunk_id AS uuid)
    )
    SELECT c.id::text,
           1 - (c.embedding <=> (SELECT embedding FROM q)) AS similarity
      FROM chunks c
     WHERE c.embedding IS NOT NULL
       AND c.document_id <> CAST(:document_id AS uuid)
       AND (SELECT embedding FROM q) IS NOT NULL
     ORDER BY c.embedding <=> (SELECT embedding FROM q)
     LIMIT :top_k
"""


def _chunk_neighbors(
    session: Any, *, chunk_id: str, document_id: str, top_k: int
) -> list[tuple[str, float]]:
    """代表チャンクの pgvector 近傍（他 document・**追加 embedding ゼロ**）。"""
    if not chunk_id:
        return []
    try:
        rows = session.execute(
            sa_text(_CHUNK_NEIGHBOR_SQL),
            {"chunk_id": chunk_id, "document_id": document_id, "top_k": int(top_k)},
        ).fetchall()
    except Exception:  # noqa: BLE001 — ベクトル近傍が引けなくても語彙一致の候補は残す
        logger.warning("chunk-proxy neighbour search failed (non-fatal)", exc_info=True)
        return []
    out: list[tuple[str, float]] = []
    for row in rows:
        try:
            similarity = float(row[1])
        except (TypeError, ValueError):
            continue
        out.append((str(row[0]), similarity))
    return out


# ---------------------------------------------------------------------------
# IK-0919: 名前によらない材料（根拠の主張・式・同じ論文の別の版）
# ---------------------------------------------------------------------------

#: 規則 ③ の起点にする代表チャンクの上限（1 部品あたり。pgvector 近傍の往復を抑える
#: コード定数 — env では緩めない）。代表 → 出典 → 根拠の主張のチャンクの順に採る。
IDENTITY_CHUNK_PROXY_MAX_ORIGINS = 4
#: 規則 ②b で「式が一致した」と数える正規化 LaTeX の最短長（``r`` / ``P`` のような
#: 記号 1 つの一致を材料にしない）。
SAME_PAPER_MIN_EQUATION_CHARS = 8
#: 規則 ②b で「主張の本文が一致した」と数える正規化本文の最短長。
SAME_PAPER_MIN_CLAIM_CHARS = 24

#: 規則 ②b の事実文（数値なし・**相手の名前を含めない** = KR10。材料だけを言う）。
SAME_PAPER_REASON_EQUATION = (
    "同じ論文の別の版（題名または arXiv ID が一致）の部品と、根拠の式が一致しました。"
)
SAME_PAPER_REASON_CLAIM = (
    "同じ論文の別の版（題名または arXiv ID が一致）の部品と、根拠の主張の本文が一致しました。"
)
SAME_PAPER_REASON_BOTH = (
    "同じ論文の別の版（題名または arXiv ID が一致）の部品と、根拠の式と主張の本文が一致しました。"
)
#: 候補が空のときに添える事実文（route 層の facts が使う。文言の正本はここ）。
SAME_PAPER_VERSIONS_NOTE = (
    "同じ論文の別の版（TeX と PDF など）の部品は、名前が違っても、根拠の式や主張の本文が"
    "同じなら候補になります。"
)

# ── 規則の版（IK-0957）─────────────────────────────────────────────────────────
#: 候補づくりの規則の版。規則を足した・変えたときに上げる（コード定数・env 非依存）。
#: 段の artifact に ``rules_version`` として残し、一覧の空状態が「いまの規則で探していない
#: 教材」を言い分けるのに使う。``r6-same-paper`` = IK-0919 の「同じ論文の別の版」規則
#: （2026-10-24）を含む版。これより前に走った段の artifact には版が無い。
#: ``r7-same-paper-symbols``（2026-10-27・第 5 波）= 同じ論文の別の版どうしに規則 ③ を
#: 当てない（IK-0980）・版の規則の理由に一致した材料を書く（IK-0981）・記号 → 概念の
#: 規則 ⑥（IK-0983）。誤った旧候補は消さず（KR7）、段の再実行で作り直す。
#: ``r8-equation-skeleton``（2026-11-21・shared_library_vision_design.md §4.2・§4.3）= 式の骨格の
#: 一致の規則 ⑦ を足し、規則 ③ を「近傍で絞り、骨格の一致で決める」に変えた（CL4: 本文の
#: 近さだけでは候補を作らない）。近さだけで立った旧候補は消さず、一覧の既定から外す。
#: ``r9-equation-tiers``（2026-11-22・§12.4）= 骨格に別名の統一を入れ（骨格のハッシュが変わる）、
#: 規則 ⑦ を段つき（骨格 → 記号と添字の塊 → 符号と並びを無視 → 部分式）にした。
#: ``r10-equation-groups``（2026-11-22・§12.5）= 式の候補を「結ばれる式の集まり」で 1 行にし
#: （1 論文 1 式・コーパス全体で 1 回導出）、一般形を外し、名前を「何を定める式か」から付け、
#: いまの導出が出さない誰も判断していない機械由来の式の候補を倒す（行は消さない）。
IDENTITY_RULES_VERSION = "r10-equation-groups"
#: いまの規則で探していない教材があるときの事実文（題名の列挙・件数なし）。
IDENTITY_RULES_UNSCANNED_FACT = (
    "いまの候補づくりの規則で、まだ候補を探していない教材があります: {titles}。"
    "教材管理のその教材の行の「パイプラインを実行 ▼」から「共通する概念の候補づくり」を実行すると、"
    "いまの規則で探し直します。"
)
#: 列挙を打ち切ったときの一文（件数は書かない）。
IDENTITY_RULES_UNSCANNED_MORE_FACT = "ほかにも、いまの規則でまだ探していない教材があります。"
#: 閲覧できる解析済みの教材をすべていまの規則で探したときの事実文。
IDENTITY_RULES_ALL_SCANNED_FACT = (
    "閲覧できる解析済みの教材は、すべていまの規則で探しました。そのうえで候補は見つかっていません。"
)
#: 列挙する題名の上限。
IDENTITY_RULES_UNSCANNED_TITLE_LIMIT = 6


def documents_not_scanned_by_current_rules(resolved_runs: dict) -> list[str]:
    """採用 run の ``identity_candidates`` がいまの規則の版で走っていない document（純関数）。

    ``resolved_runs`` は ``persistence.resolve_artifact_runs(..., policy="adopted")`` の戻り値。
    completed でない run（走行中・失敗）は判定しない（まだ結果が無いのであって、探していない
    のではない）。artifact が無い・``rules_version`` が違うものを返す（document_id 昇順）。
    """
    out: list[str] = []
    for document_id, entry in (resolved_runs or {}).items():
        if not isinstance(entry, dict) or str(entry.get("status") or "") != "completed":
            continue
        stage_outputs = entry.get("stage_outputs") or {}
        artifacts = stage_outputs.get("_artifacts") if isinstance(stage_outputs, dict) else None
        payload = artifacts.get("identity_candidates") if isinstance(artifacts, dict) else None
        if not isinstance(payload, dict) or payload.get("rules_version") != IDENTITY_RULES_VERSION:
            out.append(str(document_id))
    return sorted(out)


_CLAIM_REF_KEYS = ("claim_ids", "evidence_claims", "linked_claim_ids")
_CLAIM_REF_SCALAR_KEYS = ("claim_id",)
_EQUATION_REF_KEYS = ("equation_ids", "linked_equation_ids")
_EQUATION_REF_SCALAR_KEYS = ("equation_id",)


def _nested_refs(value: Any, list_keys: tuple[str, ...], scalar_keys: tuple[str, ...]) -> list[str]:
    """``inputs`` / ``outputs`` の入れ子から参照 ID を集める（順序保持）。"""
    out: list[str] = []
    if isinstance(value, list):
        for item in value:
            out.extend(_nested_refs(item, list_keys, scalar_keys))
        return out
    if not isinstance(value, dict):
        return out
    for key in list_keys:
        for ref in schema.as_list(value.get(key)):
            if isinstance(ref, str) and _clean(ref):
                out.append(_clean(ref))
    for key in scalar_keys:
        ref = value.get(key)
        if isinstance(ref, str) and _clean(ref):
            out.append(_clean(ref))
    for key, item in value.items():
        if key in list_keys or key in scalar_keys:
            continue
        if isinstance(item, (list, dict)):
            out.extend(_nested_refs(item, list_keys, scalar_keys))
    return out


def component_claim_refs(component: dict) -> list[str]:
    """部品の根拠の主張への参照（DB UUID / agent ID のどちらも。重複除去・順序保持）。

    持ち方は ``evidence_claims``（DB UUID に写像済み）・``linked_claim_ids``（agent ID）・
    ``inputs`` / ``outputs`` の入れ子の ``claim_ids``（写像済み）。
    """
    refs: list[str] = []
    for key in ("evidence_claims", "linked_claim_ids"):
        for ref in component.get(key) or ():
            if isinstance(ref, str) and _clean(ref):
                refs.append(_clean(ref))
    for key in ("inputs", "outputs"):
        refs.extend(_nested_refs(component.get(key) or [], _CLAIM_REF_KEYS, _CLAIM_REF_SCALAR_KEYS))
    return list(dict.fromkeys(refs))


def component_equation_refs(component: dict) -> list[str]:
    """部品の根拠の式への参照（agent equation ID。重複除去・順序保持）。"""
    refs: list[str] = []
    for ref in component.get("linked_equation_ids") or ():
        if isinstance(ref, str) and _clean(ref):
            refs.append(_clean(ref))
    for key in ("inputs", "outputs"):
        refs.extend(
            _nested_refs(component.get(key) or [], _EQUATION_REF_KEYS, _EQUATION_REF_SCALAR_KEYS)
        )
    return list(dict.fromkeys(refs))


_CLAIM_MATERIAL_SQL = """
    SELECT id::text, document_id::text, agent_claim_id, chunk_id::text,
           normalized_text, text
      FROM theory_claims_live
     WHERE document_id = ANY(CAST(:document_ids AS uuid[]))
       AND (id::text = ANY(:refs) OR agent_claim_id = ANY(:refs))
"""


def load_claim_materials(
    session: Any, *, document_ids: list[str], refs: list[str]
) -> dict[tuple[str, str], dict]:
    """部品が参照する主張の材料 ``{(document_id, ref): claim}``（live ビューのみ = KO5）。

    ``ref`` は DB UUID と agent ID の両方で引けるように 2 つのキーで索く。
    """
    doc_ids = sorted({d for d in document_ids if d})
    ref_list = sorted({r for r in refs if r})
    if not doc_ids or not ref_list:
        return {}
    try:
        rows = session.execute(
            sa_text(_CLAIM_MATERIAL_SQL), {"document_ids": doc_ids, "refs": ref_list}
        ).fetchall()
    except Exception:  # noqa: BLE001 — 材料が引けなくても名前の規則の候補は残す
        logger.warning("claim material lookup failed (non-fatal)", exc_info=True)
        return {}
    index: dict[tuple[str, str], dict] = {}
    for row in rows:
        if len(row) < 6:
            continue
        claim = {
            "id": str(row[0] or ""),
            "document_id": str(row[1] or ""),
            "agent_claim_id": str(row[2] or ""),
            "chunk_id": str(row[3] or ""),
            "normalized_text": str(row[4] or ""),
            "text": str(row[5] or ""),
        }
        for key in (claim["id"], claim["agent_claim_id"]):
            if key:
                index.setdefault((claim["document_id"], key), claim)
    return index


def _claims_of(component: dict, claim_index: dict[tuple[str, str], dict]) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for ref in component_claim_refs(component):
        claim = claim_index.get((component["document_id"], ref))
        if claim is None or claim["id"] in seen:
            continue
        seen.add(claim["id"])
        out.append(claim)
    return out


def component_origin_chunk_ids(
    component: dict, claim_index: dict[tuple[str, str], dict]
) -> list[str]:
    """規則 ③ の起点・照合先のチャンク（代表 → 出典 → 根拠の主張のチャンク。重複除去）。"""
    ids = _component_chunk_ids(component)
    for claim in _claims_of(component, claim_index):
        if claim["chunk_id"]:
            ids.append(claim["chunk_id"])
    return [i for i in dict.fromkeys(ids) if i]


_DOCUMENT_IDENTITY_SQL = """
    SELECT id::text, title, filename, source_url, source_path
      FROM documents
     WHERE id = ANY(CAST(:document_ids AS uuid[]))
"""


def paper_identity(row: dict) -> tuple[str, str]:
    """``(arXiv ID, 題名)``（純関数。正規化は paper_discovery の正本）。

    arXiv ID は ``source_url`` → ``filename`` → ``source_path`` の順に、最初に取れたもの。
    """
    from core.paper_discovery import schema as pd_schema

    arxiv_id = pd_schema.normalize_arxiv_id(_clean(row.get("source_url"))) or ""
    if not arxiv_id:
        for key in ("filename", "source_path"):
            arxiv_id = pd_schema.arxiv_id_from_filename(_clean(row.get(key)))
            if arxiv_id:
                break
    return arxiv_id, _clean(row.get("title"))


def same_paper(a: dict, b: dict) -> bool:
    """2 つの document が「同じ論文の別の版」か（決定論・非LLM。曖昧なら偽）。

    arXiv ID が両方取れて一致する、または題名が :func:`titles_match`（正規化の完全一致・
    最短長あり）で一致する。arXiv ID が両方取れて**違う**ときは題名が同じでも偽
    （同名の別論文を結ばない）。
    """
    from core.paper_discovery import schema as pd_schema

    a_id, a_title = paper_identity(a)
    b_id, b_title = paper_identity(b)
    if a_id and b_id:
        return a_id == b_id
    return bool(pd_schema.titles_match(a_title, b_title))


def resolve_same_paper_documents(
    session: Any, *, document_id: str, candidate_document_ids: list[str]
) -> set[str]:
    """``document_id`` と同じ論文の別の版にあたる document の id 集合（自分は含めない）。"""
    others = sorted({d for d in candidate_document_ids if d and d != document_id})
    if not document_id or not others:
        return set()
    try:
        rows = session.execute(
            sa_text(_DOCUMENT_IDENTITY_SQL), {"document_ids": [document_id, *others]}
        ).fetchall()
    except Exception:  # noqa: BLE001
        logger.warning("document identity lookup failed (non-fatal)", exc_info=True)
        return set()
    by_id: dict[str, dict] = {}
    for row in rows:
        if len(row) < 5:
            continue
        by_id[str(row[0])] = {
            "title": row[1], "filename": row[2], "source_url": row[3], "source_path": row[4],
        }
    me = by_id.get(document_id)
    if me is None:
        return set()
    return {doc for doc in others if doc in by_id and same_paper(me, by_id[doc])}


_EQUATION_MATERIAL_SQL = """
    SELECT document_id::text, agent_equation_id, latex, plain_text, label
      FROM knowledge_equations_live
     WHERE document_id = ANY(CAST(:document_ids AS uuid[]))
       AND agent_equation_id = ANY(:refs)
"""


def load_equation_keys(
    session: Any,
    *,
    document_ids: list[str],
    refs: list[str],
    display_labels: Optional[dict[str, str]] = None,
) -> dict[tuple[str, str], str]:
    """``{(document_id, agent_equation_id): 正規化 LaTeX}``（live ビューのみ）。

    ``display_labels`` を渡すと ``{正規化 LaTeX: 表示ラベル}``（「式 (12)」等・正本は
    ``graph_paper_layer.schema.equation_display_label``）を書き込む（IK-0981: 版の規則の
    対が「何が一致したか」を事実文で言うため。内部 ID はラベルにしない = PL7）。
    """
    doc_ids = sorted({d for d in document_ids if d})
    ref_list = sorted({r for r in refs if r})
    if not doc_ids or not ref_list:
        return {}
    try:
        rows = session.execute(
            sa_text(_EQUATION_MATERIAL_SQL), {"document_ids": doc_ids, "refs": ref_list}
        ).fetchall()
    except Exception:  # noqa: BLE001
        logger.warning("equation material lookup failed (non-fatal)", exc_info=True)
        return {}
    from episteme_graph.agents.content_normalization import normalize_equation_for_hash

    out: dict[tuple[str, str], str] = {}
    for row in rows:
        if len(row) < 4:
            continue
        key = normalize_equation_for_hash(row[2], row[3])
        if len(key) >= SAME_PAPER_MIN_EQUATION_CHARS:
            out[(str(row[0] or ""), str(row[1] or ""))] = key
            if display_labels is not None and key not in display_labels:
                display_labels[key] = _equation_display(row)
    return out


def _equation_display(row: Any) -> str:
    """式の行の表示ラベル（fail-soft・取れなければ空文字）。"""
    try:
        from core.graph_paper_layer.schema import equation_display_label

        return equation_display_label({
            "label": row[4] if len(row) > 4 else "",
            "latex": row[2] or "",
            "plain_text": row[3] or "",
        })
    except Exception:  # noqa: BLE001 — 表示の補助
        return ""


def component_material_keys(
    component: dict,
    *,
    claim_index: dict[tuple[str, str], dict],
    equation_keys: dict[tuple[str, str], str],
    claim_excerpts: Optional[dict[str, str]] = None,
) -> set[tuple[str, str]]:
    """部品の名前によらない材料 ``{("equation"|"claim", 正規化文字列)}``（純関数）。

    ``claim_excerpts`` を渡すと ``{正規化本文: 主張の冒頭}`` を書き込む（IK-0981）。
    """
    from episteme_graph.agents.content_normalization import normalize_text_for_hash

    keys: set[tuple[str, str]] = set()
    for ref in component_equation_refs(component):
        key = equation_keys.get((component["document_id"], ref))
        if key:
            keys.add(("equation", key))
    for claim in _claims_of(component, claim_index):
        text = normalize_text_for_hash(claim["normalized_text"] or claim["text"])
        if len(text) >= SAME_PAPER_MIN_CLAIM_CHARS:
            keys.add(("claim", text))
            if claim_excerpts is not None and text not in claim_excerpts:
                claim_excerpts[text] = _claim_head(claim["text"] or claim["normalized_text"])
    return keys


#: 一致した主張の冒頭として理由に載せる文字数（全文は載せない）。
SAME_PAPER_CLAIM_HEAD_CHARS = 40
#: 理由に並べる一致した材料の上限。
SAME_PAPER_MATCHED_ITEMS_MAX = 3
#: 版の規則の対であることの印（リンクの ``evidence`` に残し、一覧・詳細が根拠の種類を
#: 「表記の一致」ではなく「同じ論文の別の版での一致」と言い分ける — IK-0981）。
SAME_PAPER_BASIS = "same_paper_version"
#: 版の規則の対の根拠の呼び名（``mapping_justification`` の訳語とは別に添える）。
SAME_PAPER_BASIS_LABEL = "同じ論文の別の版での一致"


def _claim_head(text: Any) -> str:
    raw = " ".join(str(text or "").split())
    if len(raw) <= SAME_PAPER_CLAIM_HEAD_CHARS:
        return raw
    return raw[:SAME_PAPER_CLAIM_HEAD_CHARS].rstrip() + "…"


def same_paper_matched_items(
    shared: set[tuple[str, str]],
    *,
    equation_labels: dict[str, str],
    claim_excerpts: dict[str, str],
) -> list[str]:
    """一致した材料を読める語に（式は「式 (12)」、主張は冒頭の引用。決定論の順・上限あり）。"""
    out: list[str] = []
    for kind, key in sorted(shared, key=lambda pair: (pair[0] != "equation", pair[1])):
        if kind == "equation":
            label = (equation_labels.get(key) or "").strip()
            item = label or "番号のない式"
        else:
            head = (claim_excerpts.get(key) or "").strip()
            item = f"主張「{head}」" if head else ""
        if item and item not in out:
            out.append(item)
        if len(out) >= SAME_PAPER_MATCHED_ITEMS_MAX:
            break
    return out


def same_paper_twin(
    component: dict,
    *,
    candidates: list[dict],
    materials: dict[str, set[tuple[str, str]]],
    linked: set[str],
) -> tuple[Optional[dict], set[str]]:
    """規則 ②b: 同じ論文の別の版の部品のうち、材料を最も多く共有する未リンクの 1 件。

    同点は ``candidates`` の並び（``document_id, created_at, id``）で先勝ち。共有の多さは
    選ぶためだけに使い、どこにも書かない（KR6）。戻り値の 2 つ目は一致した材料の種類。
    """
    mine = materials.get(component["id"]) or set()
    if not mine:
        return None, set()
    best: Optional[dict] = None
    best_shared: set[tuple[str, str]] = set()
    for other in candidates:
        if other["id"] in linked or other["id"] == component["id"]:
            continue
        shared = mine & (materials.get(other["id"]) or set())
        if len(shared) > len(best_shared):
            best, best_shared = other, shared
    return best, {kind for kind, _ in best_shared}


def _same_paper_reason(kinds: set[str], matched_items: Optional[list[str]] = None) -> str:
    """版の規則の理由（材料の種類の文 + 一致した材料の列挙 — IK-0981）。"""
    if {"equation", "claim"} <= kinds:
        base = SAME_PAPER_REASON_BOTH
    elif "equation" in kinds:
        base = SAME_PAPER_REASON_EQUATION
    else:
        base = SAME_PAPER_REASON_CLAIM
    items = [i for i in (matched_items or []) if i]
    if not items:
        return base
    return base + SAME_PAPER_MATCHED_PREFIX + "、".join(items) + "。"


#: 一致した材料の列挙の前置き（IK-0981）。
SAME_PAPER_MATCHED_PREFIX = "一致したもの: "


# ---------------------------------------------------------------------------
# 候補の書き込み（すべて candidate。確定は人間 = KR2）
# ---------------------------------------------------------------------------


#: 規則 ②b の作り直し（IK-0980）で、同じ名前の旧候補エントリ（文の近さで立った誤った対）に
#: 正しい対を相乗りさせないための ``candidate_key`` の接尾辞。
SAME_PAPER_REBUILD_KEY_SUFFIX = "same-paper"


def _ensure_candidate_entry(
    *, domain_key: str, name: str, component: dict, other: dict, justification: str,
    key_suffix: str = "",
) -> Optional[dict]:
    """候補エントリを 1 行確保する（``dismissed`` は再提案しない = LS3）。"""
    candidate_key = schema.build_candidate_key(domain_key, name)
    if key_suffix:
        candidate_key = schema.KEY_SEPARATOR.join((candidate_key, key_suffix))
    try:
        existing = library_store.get_entry_by_candidate_key(candidate_key)
    except Exception:  # noqa: BLE001
        logger.warning("candidate entry lookup failed (non-fatal)", exc_info=True)
        return None
    if existing is not None:
        if existing.get("review_status") == schema.REVIEW_STATUS_DISMISSED:
            return None
        return existing
    try:
        return library_store.create_entry(
            domain_key=domain_key,
            entry_type=schema.entry_type_for_component_type(component.get("component_type")),
            name=name,
            source_component_ids=[component["id"], other["id"]],
            source_document_ids=[component["document_id"], other["document_id"]],
            review_status=schema.REVIEW_STATUS_CANDIDATE,
            mapping_justification=justification,
            candidate_key=candidate_key,
        )
    except Exception:  # noqa: BLE001 — 1 件作れなくても他の候補は残す
        logger.warning("failed to create candidate entry (non-fatal)", exc_info=True)
        return None


def _claim_element_ref(claim_id: str, document_id: str) -> ElementRef:
    """主張の ElementRef（規則 ④。live ビューから読んだ行なので実在は確認済み）。"""
    ref = ElementRef(
        scope=SCOPE_DOCUMENT,
        element_type=ELEMENT_THEORY_CLAIM,
        element_id=str(claim_id),
        document_id=str(document_id),
    )
    ref.validate()
    return ref


#: 同一性リンクの evidence に載せる主張本文の長さ（§7）。全文は載せない。
CLAIM_EVIDENCE_MAX_CHARS = 200


def _claim_concept_links(
    claims: list[dict],
    *,
    document_id: str,
    entries_by_id: dict[str, dict],
    linked_pairs: set[tuple[str, str]],
    budget: int,
) -> tuple[int, bool]:
    """規則 ④: 接地済み主張 → 確定済みエントリの同一性リンク候補（``(本数, 打ち切り)``）。

    ``entry_id`` を持つ ``concepts`` 要素だけが対象で、指す先が確定・公開中の
    エントリでなければ**作らない**（retired / dismissed を復活させない）。既にリンクの
    ある ``(claim, entry)`` の組は再提案しない（KR7）。
    """
    created = 0
    for claim in claims:
        claim_id = _clean(claim.get("id"))
        if not claim_id:
            continue
        seen_entries: set[str] = set()
        for concept in claim.get("concepts") or ():
            if not isinstance(concept, dict):
                continue
            entry_id = _clean(concept.get("entry_id"))
            if not entry_id or entry_id in seen_entries:
                continue
            entry = entries_by_id.get(entry_id)
            if entry is None:
                continue
            if (claim_id, entry_id) in linked_pairs:
                seen_entries.add(entry_id)
                continue
            if created >= budget:
                return created, True
            justification = _clean(concept.get("mapping_justification"))
            if not schema.is_valid_justification(justification):
                justification = schema.JUSTIFICATION_LEXICAL
            name = _clean(concept.get("name")) or entry["name"]
            link = _link_claim(
                claim,
                entry,
                document_id=document_id,
                local_name=name,
                justification=justification,
            )
            seen_entries.add(entry_id)
            if link is not None:
                created += 1
                linked_pairs.add((claim_id, entry_id))
    return created, False


def _claim_link_reason(entry: dict, justification: str) -> str:
    if justification == schema.JUSTIFICATION_LEXICAL:
        return f"この主張の本文に概念「{entry['name']}」が現れました。"
    return f"この主張は解析結果で概念「{entry['name']}」に結ばれています。"


def _link_claim(
    claim: dict, entry: dict, *, document_id: str, local_name: str, justification: str,
) -> Optional[dict]:
    """主張 → エントリの同一性リンク候補を 1 本作る（既存行があればそのまま返る）。"""
    excerpt = _clean(claim.get("text"))[:CLAIM_EVIDENCE_MAX_CHARS]
    try:
        return _identity_links.create_candidate(
            _claim_element_ref(claim["id"], document_id),
            entry["id"],
            local_expression={"name": local_name},
            evidence=[{"claim_text": excerpt}] if excerpt else None,
            reason=_claim_link_reason(entry, justification),
            mapping_justification=justification,
        )
    except Exception:  # noqa: BLE001 — 1 本作れなくても他の候補は残す
        logger.warning(
            "failed to create claim identity link candidate (non-fatal)", exc_info=True
        )
        return None


def _link(
    component: dict, entry_id: str, *, justification: str, reason: str,
    confidence: Optional[float] = None, evidence: Optional[list] = None,
) -> Optional[dict]:
    """同一性リンク候補を 1 本作る（既存行があればそのまま返る = P4）。"""
    try:
        return _identity_links.create_candidate(
            _element_ref(component["id"], component["document_id"]),
            entry_id,
            local_expression={"name": component.get("name") or ""},
            evidence=evidence,
            reason=reason,
            confidence=confidence,
            mapping_justification=justification,
        )
    except Exception:  # noqa: BLE001 — 1 本作れなくても他の候補は残す
        logger.warning("failed to create identity link candidate (non-fatal)", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# 本体
# ---------------------------------------------------------------------------


def resolve_domain_key(session: Any, document_id: str, run_id: str | None) -> str:
    """候補エントリの ``domain_key`` を 3 段で解決する（§6.2 の 2）。

    ``corpus.document_domain_keys`` の先頭 → run の ``cartridge_id`` →
    :data:`core.library.schema.DOMAIN_KEY_UNASSIGNED`。**推測で分野名を作らない**。
    """
    try:
        keys = _corpus.document_domain_keys(session, document_id) or []
    except Exception:  # noqa: BLE001
        logger.warning("document domain lookup failed (non-fatal)", exc_info=True)
        keys = []
    for key in keys:
        if _clean(key):
            return _clean(key)
    if run_id:
        try:
            row = session.execute(
                sa_text(
                    "SELECT COALESCE(cartridge_id, '') FROM document_analysis_runs "
                    "WHERE id = CAST(:run_id AS uuid) LIMIT 1"
                ),
                {"run_id": run_id},
            ).fetchone()
        except Exception:  # noqa: BLE001
            logger.warning("analysis run cartridge lookup failed (non-fatal)", exc_info=True)
            row = None
        if row and _clean(row[0]):
            return _clean(row[0])
    return schema.DOMAIN_KEY_UNASSIGNED


def _document_domain_key(session: Any, document_id: str) -> str:
    """1 論文の分野（コースの分野 → 最新 run の ``cartridge_id`` → ``unassigned``）。"""
    try:
        row = session.execute(
            sa_text(
                "SELECT id::text FROM document_analysis_runs WHERE document_id = CAST(:d AS uuid) "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"d": document_id},
        ).fetchone()
    except Exception:  # noqa: BLE001
        logger.debug("latest run lookup failed (non-fatal)", exc_info=True)
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            pass
        row = None
    return resolve_domain_key(session, document_id, str(row[0]) if row else None)


def group_domain_key(session: Any, document_ids: list[str], *, cache: dict[str, str] | None = None) -> str:
    """複数の論文にまたがる候補の分野（IK-1212）。

    **支持する論文すべての分野が一致したときだけ**その分野、ひとつでも違う・引けなければ
    ``unassigned``。流した 1 本の論文（の run の既定の分野）で決めると、宇宙論の式が
    素粒子物理に入った（T1-3）。推測で分野名を作らない。
    """
    cache = cache if cache is not None else {}
    keys: set[str] = set()
    for doc in document_ids:
        doc = _clean(doc)
        if not doc:
            continue
        if doc not in cache:
            cache[doc] = _document_domain_key(session, doc)
        keys.add(cache[doc] or schema.DOMAIN_KEY_UNASSIGNED)
    if len(keys) == 1:
        return next(iter(keys))
    return schema.DOMAIN_KEY_UNASSIGNED


def run_identity_candidates(
    *, document_id: str, run_id: str | None = None, session: Any = None
) -> dict:
    """§6.2 の 1〜6 を実行する（決定論・非LLM・追加 embedding ゼロ）。

    Args:
        document_id: 対象 document（``documents.id`` の UUID 文字列）。
        run_id: この候補を出した解析 run（監査の帰属）。
        session: SQLAlchemy セッション。``None`` なら自前で開閉する
            （パイプラインステージからはこちら）。

    Returns:
        ``{"document_id", "domain_key", "entries_created", "links_created",
        "components_with_candidates", "coverage"}``。``coverage`` は Phase 0 の共通
        報告形式（``population`` = 親 component 数）。**教員 UI へ出す数値ではない**
        （stage_outputs の中の取りこぼし報告 = KR6 の対象外の内部報告）。

    Note:
        候補エントリ（``library_store.create_entry``）と同一性リンク
        （``identity_links.create_candidate``）はそれぞれ自前のトランザクションで
        書く（既存の公開面がそうなっているため）。全体は 1 トランザクションでは
        ないが、``candidate_key`` と 4 列 UNIQUE により**再実行が安全**（冪等）で、
        途中で落ちても作れたところまでが残る（P4: 情報を落とさない）。
    """
    doc_id = _clean(document_id)
    settings = get_settings()
    limit = int(getattr(settings, "identity_candidates_max_per_document", 0) or 0)
    module_limit = int(
        getattr(settings, "identity_module_candidates_max_per_document", 0) or 0
    )

    with _session_scope(session) as sess:
        parents = load_parent_components(sess, doc_id) if doc_id else []
        population = len(parents)
        if not doc_id:
            return _result(
                doc_id, "", 0, 0, 0, population, 0, [], module_stats=_empty_module_stats()
            )
        if limit <= 0:
            base = {
                "domain_key": "",
                "entries_created": 0,
                "links_created": 0,
                "duplicate_by_component": {},
                "processed": 0,
                "reasons": ["candidate_limit_is_zero"],
            }
        else:
            base = _run_component_and_claim_rules(
                sess, doc_id=doc_id, run_id=run_id, limit=limit, parents=parents
            )

        # -- 規則 ⑤: 理論モジュールの構造の一致（§13.8。上限は別枠）--------------
        try:
            module_stats = run_structural_module_rule(
                sess, document_id=doc_id, limit=module_limit
            )
        except Exception:  # noqa: BLE001 — 規則 ⑤ が落ちても ①〜④ の候補は残す
            logger.warning("structural module candidates failed (non-fatal)", exc_info=True)
            module_stats = _empty_module_stats(reasons=["module_rule_failed"])

        # -- 規則 ⑦: 式の骨格の一致（shared_library_vision_design.md §4.3。上限は別枠）----
        equation_limit = int(
            getattr(settings, "identity_equation_candidates_max_per_document", 0) or 0
        )
        try:
            equation_stats = run_equation_skeleton_rule(
                sess,
                document_id=doc_id,
                limit=equation_limit,
                domain_key=base.get("domain_key") or resolve_domain_key(sess, doc_id, run_id),
            )
        except Exception:  # noqa: BLE001 — 規則 ⑦ が落ちても ①〜⑤ の候補は残す
            logger.warning("equation skeleton candidates failed (non-fatal)", exc_info=True)
            equation_stats = _empty_equation_stats(reasons=["equation_rule_failed"])

        # -- 規則 ⑥: 記号 → 概念（IK-0983。確定済みエントリの名前・別名の語境界一致）--
        try:
            from core.library.symbol_concepts import derive_symbol_concept_candidates

            symbol_stats = derive_symbol_concept_candidates(sess, document_ids=[doc_id])
        except Exception:  # noqa: BLE001 — 規則 ⑥ が落ちても ①〜⑤ の候補は残す
            logger.warning("symbol concept candidates failed (non-fatal)", exc_info=True)
            symbol_stats = {"symbols_scanned": 0, "links_created": 0, "truncated": False}

        entries_created = base["entries_created"] + equation_stats["equation_entries_created"]
        links_created = (
            base["links_created"]
            + int(symbol_stats.get("links_created") or 0)
            + equation_stats["equation_links_created"]
        )
        duplicate_by_component = base["duplicate_by_component"]

        # -- 4. duplicate_candidates への書き戻し + 監査 ---------------------
        written = 0
        module_touched = (
            module_stats["module_entries_created"] or module_stats["module_links_created"]
        )
        if duplicate_by_component or links_created or module_touched:
            from core.document_pipeline import persistence as _persistence

            for component_id, items in duplicate_by_component.items():
                try:
                    _persistence.set_duplicate_candidates(sess, component_id, items)
                    written += 1
                except Exception:  # noqa: BLE001
                    logger.warning(
                        "failed to store duplicate_candidates (non-fatal)", exc_info=True
                    )
            try:
                _persistence.record_knowledge_audit(
                    sess,
                    document_id=doc_id,
                    run_id=run_id,
                    stats={
                        "identity_candidates": {
                            "entries": entries_created,
                            "links": links_created,
                            "components": written,
                            "modules": {
                                "entries": module_stats["module_entries_created"],
                                "links": module_stats["module_links_created"],
                            },
                            "equations": {
                                "entries": equation_stats["equation_entries_created"],
                                "links": equation_stats["equation_links_created"],
                            },
                        }
                    },
                )
            except Exception:  # noqa: BLE001 — 監査で候補生成を落とさない（非致命ステージ）
                logger.warning("identity candidate audit failed (non-fatal)", exc_info=True)

        return _result(
            doc_id,
            base["domain_key"],
            entries_created,
            links_created,
            written,
            population,
            base["processed"],
            base["reasons"],
            module_stats=module_stats,
            symbol_stats=symbol_stats,
            equation_stats=equation_stats,
            proximity_without_shape=bool(base.get("proximity_without_shape")),
        )


def _run_component_and_claim_rules(
    sess: Any, *, doc_id: str, run_id: str | None, limit: int, parents: list[dict]
) -> dict:
    """規則 ①〜④（上限は合算）。書き戻しと監査は呼び出し側（:func:`run_identity_candidates`）。"""
    domain_key = resolve_domain_key(sess, doc_id, run_id)
    entries_by_id, entry_index = _load_confirmed_entry_keys(sess)
    # 規則 ④ は component が 1 つも無い document でも成立する（主張は別に在る）。
    others = load_other_parent_components(sess, doc_id) if parents else []
    # IK-0919: 根拠の主張（chunk_id・本文）を名前によらない材料として引く（1 クエリ）。
    claim_index = (
        load_claim_materials(
            sess,
            document_ids=[doc_id] + [o["document_id"] for o in others],
            refs=[ref for c in [*parents, *others] for ref in component_claim_refs(c)],
        )
        if parents
        else {}
    )
    # IK-0919 規則 ②b: 先に文書単位で「同じ論文の別の版」を解き、その版の部品とだけ
    # 式・主張の本文の一致で対にする（名前を使わない）。
    same_paper_docs = (
        resolve_same_paper_documents(
            sess,
            document_id=doc_id,
            candidate_document_ids=[o["document_id"] for o in others],
        )
        if parents
        else set()
    )
    others_by_normalized: dict[str, list[dict]] = {}
    others_by_chunk: dict[str, list[dict]] = {}
    for other in others:
        others_by_normalized.setdefault(
            schema.normalize_label(other["name"]), []
        ).append(other)
        # IK-0980（オーナー判断）: 同じ論文の別の版どうしでは文の近さ（chunk-proxy）を
        # 候補の材料にしない — 2 版の本文は一致して当然で、近傍は「同じ文の近くにある別の
        # 部品」を指す。別の版の部品は規則 ②b（式・主張の本文の一致）だけで対にする。
        if other["document_id"] in same_paper_docs:
            continue
        for chunk_id in component_origin_chunk_ids(other, claim_index):
            others_by_chunk.setdefault(chunk_id, []).append(other)

    same_paper_others = [o for o in others if o["document_id"] in same_paper_docs]
    materials: dict[str, set[tuple[str, str]]] = {}
    equation_labels: dict[str, str] = {}
    claim_excerpts: dict[str, str] = {}
    if same_paper_others:
        equation_keys = load_equation_keys(
            sess,
            document_ids=[doc_id, *sorted(same_paper_docs)],
            refs=[
                ref
                for c in [*parents, *same_paper_others]
                for ref in component_equation_refs(c)
            ],
            display_labels=equation_labels,
        )
        for target in [*parents, *same_paper_others]:
            materials[target["id"]] = component_material_keys(
                target,
                claim_index=claim_index,
                equation_keys=equation_keys,
                claim_excerpts=claim_excerpts,
            )

    linked = (
        _linked_component_ids(
            sess, [c["id"] for c in parents] + [o["id"] for o in others]
        )
        if parents
        else set()
    )

    # IK-0980: 同じ論文の別の版があるときだけ、未決の chunk-proxy 候補しか持たない部品を
    # 規則 ②b にもう一度かける（誤った旧候補は残したまま、正しい対を作り直す）。
    proxy_only = (
        _undecided_proxy_only_component_ids(
            sess, [c["id"] for c in parents] + [o["id"] for o in same_paper_others]
        )
        if same_paper_others
        else set()
    )
    linked_for_same_paper = linked - proxy_only

    entries_created = 0
    links_created = 0
    duplicate_by_component: dict[str, list[dict]] = {}
    reasons: list[str] = []
    processed = 0
    skeleton_index: Optional[dict[str, dict[str, dict]]] = None
    proximity_without_shape = False

    for component in parents:
        if entries_created + links_created >= limit:
            reasons.append("candidate_limit")
            break
        processed += 1
        normalized = schema.normalize_label(component["name"])
        if not normalized:
            continue

        # -- 1. 既存 entry への語彙一致 ---------------------------------
        matched = [
            entries_by_id[eid]
            for eid in entry_index.get(normalized, [])
            if eid in entries_by_id
        ]
        if matched:
            entry = matched[0]
            link = _link(
                component,
                entry["id"],
                justification=schema.JUSTIFICATION_LEXICAL,
                reason=f"概念「{entry['name']}」と表記が一致しました。",
            )
            if link is not None:
                links_created += 1
                duplicate_by_component.setdefault(component["id"], []).append(
                    {
                        "component_id": component["id"],
                        "document_id": component["document_id"],
                        "entry_id": entry["id"],
                        "mapping_justification": schema.JUSTIFICATION_LEXICAL,
                    }
                )
            continue

        retry_same_paper_only = component["id"] in linked and component["id"] in proxy_only
        if component["id"] in linked and not retry_same_paper_only:
            continue

        # -- 2. 他 document の component との語彙一致 --------------------
        twin = (
            None
            if retry_same_paper_only
            else _first_unlinked(others_by_normalized.get(normalized), linked)
        )
        justification = schema.JUSTIFICATION_LEXICAL
        similarity: Optional[float] = None
        reason: Optional[str] = None
        link_evidence: Optional[list] = None
        evidence_by_target: dict[str, list] = {}
        entry_name = ""
        if twin is None and same_paper_others:
            # -- 2b. 同じ論文の別の版の部品と、式・主張の本文が一致（IK-0919）--
            twin, kinds = same_paper_twin(
                component,
                candidates=same_paper_others,
                materials=materials,
                linked=linked_for_same_paper,
            )
            if twin is not None:
                shared = (materials.get(component["id"]) or set()) & (
                    materials.get(twin["id"]) or set()
                )
                matched = same_paper_matched_items(
                    shared, equation_labels=equation_labels, claim_excerpts=claim_excerpts
                )
                reason = _same_paper_reason(kinds, matched)
                link_evidence = [{"basis": SAME_PAPER_BASIS, "matched": matched}]
        if twin is None and retry_same_paper_only:
            continue
        if twin is None:
            # -- 3. chunk-proxy ベクトル近傍で**探す範囲を絞り**、骨格の一致で決める（CL4）--
            # 本文の近さは単独の根拠にしない（shared_library_vision_design.md §4.2）。近傍の
            # 部品のうち、根拠の式が記号を読み替えると同じ形（骨格の一致）になるものだけを
            # 候補にする。近いが形の合わない組は候補にせず、探した事実だけ残す。
            if skeleton_index is None:
                skeleton_index = load_component_equation_skeletons(
                    sess,
                    components=[*parents, *others],
                )
            twin, shape = _chunk_proxy_shape_twin(
                sess,
                component=component,
                others_by_chunk=others_by_chunk,
                linked=linked,
                claim_index=claim_index,
                skeleton_index=skeleton_index,
            )
            if twin is None:
                if shape == "proximity_only":
                    proximity_without_shape = True
                continue
            justification = schema.JUSTIFICATION_SKELETON
            reason = PROXY_SKELETON_LINK_REASON
            evidence_by_target = {
                component["id"]: [shape["a"]],
                twin["id"]: [shape["b"]],
            }
            entry_name = shape.get("provisional_name") or ""
        if twin is None:
            continue

        entry = _ensure_candidate_entry(
            domain_key=domain_key,
            name=entry_name or component["name"],
            component=component,
            other=twin,
            justification=justification,
            key_suffix=SAME_PAPER_REBUILD_KEY_SUFFIX if retry_same_paper_only else "",
        )
        if entry is None:
            continue
        if entry.get("review_status") == schema.REVIEW_STATUS_CANDIDATE:
            entries_created += 1
        for target, target_similarity in ((component, similarity), (twin, similarity)):
            link = _link(
                target,
                entry["id"],
                justification=justification,
                reason=reason or _twin_reason(justification, component, twin),
                confidence=target_similarity,
                evidence=evidence_by_target.get(target["id"], link_evidence),
            )
            if link is None:
                continue
            links_created += 1
            linked.add(target["id"])
            linked_for_same_paper.add(target["id"])
            duplicate_by_component.setdefault(target["id"], []).append(
                {
                    "component_id": target["id"],
                    "document_id": target["document_id"],
                    "entry_id": entry["id"],
                    "mapping_justification": justification,
                }
            )

    # -- 規則 ④: 接地済み主張 → 確定済みエントリ（CG §7）------------------
    # component の候補（規則 ①〜③）と**上限を合算**する。entry は作らない。
    try:
        grounded_claims = load_grounded_claims(sess, doc_id)
    except Exception:  # noqa: BLE001 — 主張が読めなくても component 側の候補は残す
        logger.warning("grounded claim lookup failed (non-fatal)", exc_info=True)
        grounded_claims = []
    if grounded_claims:
        claim_links, claim_truncated = _claim_concept_links(
            grounded_claims,
            document_id=doc_id,
            entries_by_id=entries_by_id,
            linked_pairs=_linked_claim_pairs(sess),
            budget=max(limit - (entries_created + links_created), 0),
        )
        links_created += claim_links
        if claim_truncated and "candidate_limit" not in reasons:
            reasons.append("candidate_limit")

    return {
        "domain_key": domain_key,
        "entries_created": entries_created,
        "links_created": links_created,
        "duplicate_by_component": duplicate_by_component,
        "processed": processed,
        "reasons": reasons,
        "proximity_without_shape": proximity_without_shape,
    }


def _component_chunk_ids(component: dict) -> list[str]:
    """component の代表 / 出典チャンク id（重複除去・順序保持）。"""
    ids = [_clean(component.get("primary_chunk_id"))]
    for value in component.get("source_chunks") or ():
        if isinstance(value, str):
            ids.append(_clean(value))
        elif isinstance(value, dict):
            ids.append(_clean(value.get("chunk_id") or value.get("id")))
    return [i for i in dict.fromkeys(ids) if i]


def _first_unlinked(candidates: Any, linked: set[str]) -> Optional[dict]:
    for candidate in candidates or ():
        if candidate["id"] not in linked:
            return candidate
    return None


#: 規則 ③（近傍 + 骨格の一致）のリンクに添える固定文（相手の名前・式を入れない = KR10）。
PROXY_SKELETON_LINK_REASON = (
    "別の論文の部品と、根拠の式が記号を読み替えると同じ形になりました（骨格の一致）。"
    "本文の近さは探す範囲を絞るためだけに使っています。"
)


def _chunk_proxy_shape_twin(
    session: Any,
    *,
    component: dict,
    others_by_chunk: dict[str, list[dict]],
    linked: set[str],
    claim_index: Optional[dict[tuple[str, str], dict]] = None,
    skeleton_index: Optional[dict[str, dict[str, dict]]] = None,
) -> tuple[Optional[dict], Any]:
    """chunk-proxy 近傍で絞った相手のうち、根拠の式の骨格が一致する未リンクの部品を 1 件。

    CL4: 近さだけでは候補にしない。戻り値は ``(相手, 根拠の evidence)``。近傍に相手は
    居たが形が合わなかったときは ``(None, "proximity_only")``、近傍に相手が居なければ
    ``(None, None)``。起点のチャンクは代表 → 出典 → 根拠の主張の順で、上限は
    :data:`IDENTITY_CHUNK_PROXY_MAX_ORIGINS`（IK-0919）。近さの値はどこにも書かない。
    """
    mine = (skeleton_index or {}).get(component["id"]) or {}
    origins = component_origin_chunk_ids(component, claim_index or {})
    saw_neighbour = False
    for chunk_id in origins[:IDENTITY_CHUNK_PROXY_MAX_ORIGINS]:
        neighbours = _chunk_neighbors(
            session,
            chunk_id=chunk_id,
            document_id=component["document_id"],
            top_k=schema.IDENTITY_CHUNK_TOPK,
        )
        for neighbour_id, similarity in neighbours:
            if similarity < schema.IDENTITY_CHUNK_PROXY_THRESHOLD:
                continue
            for twin in others_by_chunk.get(neighbour_id) or ():
                if twin["id"] in linked:
                    continue
                saw_neighbour = True
                theirs = (skeleton_index or {}).get(twin["id"]) or {}
                shared = sorted(set(mine) & set(theirs))
                if not shared:
                    continue
                digest = shared[0]
                return twin, _skeleton_evidence(
                    mine[digest], theirs[digest], narrowed_by_proximity=True
                )
    return None, ("proximity_only" if saw_neighbour else None)


def _twin_reason(justification: str, component: dict, twin: dict) -> str:
    """候補に添える事実文（数値なし・**相手の名前を含めない**）。

    P3-R3: この文はエントリ行（``mapping_justification`` / reason）に残り、
    可視性ゲートを通らずに読み手へ届く。相手 component の名前をここに焼き込むと、
    閲覧できない論文の記述が文面だけ漏れる。相手の素性は可視性を通った
    ``links[]`` / ``supporting_titles`` 側でのみ示す（KR10 / §9.1 と同じ規律）。
    """
    if justification == schema.JUSTIFICATION_LEXICAL:
        return "別の論文の記述と表記が一致しました。"
    return "別の論文の記述と本文の意味が近いと測定されました。"


def _result(
    document_id: str,
    domain_key: str,
    entries_created: int,
    links_created: int,
    components_with_candidates: int,
    population: int,
    processed: int,
    reasons: list[str],
    *,
    module_stats: dict | None = None,
    symbol_stats: dict | None = None,
    equation_stats: dict | None = None,
    proximity_without_shape: bool = False,
) -> dict:
    from episteme_graph.agents.coverage_report import build_coverage_report

    stats = module_stats or _empty_module_stats()
    equations = equation_stats or _empty_equation_stats()
    symbols = symbol_stats or {}
    return {
        "document_id": document_id,
        "domain_key": domain_key,
        "entries_created": entries_created,
        "links_created": links_created,
        "components_with_candidates": components_with_candidates,
        "coverage": build_coverage_report(
            population=population,
            processed=processed,
            reasons=reasons,
            unit="components",
        ),
        # 規則 ⑤（§13.8）。既存キーは不変で、ここから下が追加分。
        "module_entries_created": stats["module_entries_created"],
        "module_links_created": stats["module_links_created"],
        "coverage_modules": stats["coverage_modules"],
        # IK-0957: どの規則の版で探したか（一覧の空状態が「探していない」を言い分ける）。
        "rules_version": IDENTITY_RULES_VERSION,
        # IK-0983: 規則 ⑥（記号 → 概念）の内部報告（画面に数値を出さない）。
        "symbol_links_created": int(symbols.get("links_created") or 0),
        "symbol_candidates_truncated": bool(symbols.get("truncated")),
        # 規則 ⑦（式の骨格の一致・shared_library_vision_design.md §12）の内部報告。
        "equation_entries_created": equations["equation_entries_created"],
        "equation_links_created": equations["equation_links_created"],
        "coverage_equations": equations["coverage_equations"],
        # §12.5: 一般形を外したか・旧い機械由来の式の候補を倒したか（真偽のみ・画面に件数を出さない）。
        "equation_generic_forms_skipped": bool(equations.get("equation_generic_forms_skipped")),
        "equation_candidates_retired": bool(equations.get("equation_candidates_retired")),
        # CL4: 近傍に部品は居たが形（骨格）が合わず候補にしなかった事実（真偽のみ）。
        "proximity_without_shape": bool(proximity_without_shape),
    }


# ---------------------------------------------------------------------------
# 規則 ⑤ — 理論モジュールの構造の一致（theory_module_layer_design.md §13.8）
# ---------------------------------------------------------------------------

#: 構造エントリへの同一性リンクに添える固定文（TM15: 相手論文の中身・理論対象・式番号を
#: 入れない。相手の素性は可視性を通る ``links[]`` / ``supporting_titles`` と ``related`` の
#: タイトル列挙でだけ示す = KR10）。
STRUCTURAL_LINK_REASON = "別の論文のモジュールと、工程の型と受け渡す式の形が一致しました。"
#: 工程の型が 1 つも訳せなかったときの構造エントリの名前。
STRUCTURAL_ENTRY_FALLBACK_NAME = "理論モジュールの構造"
#: 構造エントリの名前の接尾辞（「定義・代入・近似の構造」）。
STRUCTURAL_ENTRY_NAME_SUFFIX = "の構造"
#: 名前に並べる工程の型の上限（長い名前にしない。教員が確定時に直してよい）。
STRUCTURAL_ENTRY_MAX_VERBS = 6
#: 構造エントリの種別を ``theory`` にする主たる段階（それ以外は ``method``）。
STRUCTURAL_THEORY_STAGE = "theory_basis"

_MODULE_COLUMNS = """
    id::text, document_id::text, agent_module_key, rule_version, level,
    visual_label, process_verbs, dominant_stage, structure_fingerprint,
    identity_eligible, member_steps
"""


def _empty_module_stats(*, reasons: list[str] | None = None) -> dict:
    from episteme_graph.agents.coverage_report import build_coverage_report

    return {
        "module_entries_created": 0,
        "module_links_created": 0,
        "coverage_modules": build_coverage_report(
            population=0, processed=0, reasons=list(reasons or []), unit="theory_modules"
        ),
    }


def _row_to_module(row: Any) -> dict:
    return {
        "id": str(row[0]),
        "document_id": str(row[1] or ""),
        "agent_module_key": str(row[2] or ""),
        "rule_version": str(row[3] or ""),
        "level": str(row[4] or ""),
        "visual_label": str(row[5] or ""),
        "process_verbs": [str(v) for v in schema.as_list(row[6]) if isinstance(v, str)],
        "dominant_stage": str(row[7] or ""),
        "structure_fingerprint": str(row[8] or ""),
        "identity_eligible": bool(row[9]),
        "member_steps": [m for m in schema.as_list(row[10]) if isinstance(m, dict)],
    }


def _module_rule_constants() -> tuple[str, str, int, int]:
    """``(RULE_VERSION, LEVEL_OUTER, 成員の下限, 工程の型の種類の下限)``（コード定数・env 非依存）。

    正本は ``core/theory_modules/schema.py``（§13.4）。関数内 import なのは、
    ``core.library`` を読むだけの経路に理論モジュール層の import を持ち込まないため。
    """
    from core.theory_modules import schema as tm_schema

    return (
        tm_schema.RULE_VERSION,
        tm_schema.LEVEL_OUTER,
        int(tm_schema.MODULE_IDENTITY_MIN_MEMBERS),
        int(tm_schema.MODULE_IDENTITY_MIN_PROCESS_KINDS),
    )


def module_meets_identity_floor(
    module: dict, *, rule_version: str, level_outer: str, min_members: int, min_kinds: int
) -> bool:
    """規則 ⑤ の母集合の判定（純関数）。

    保存時の判定（``identity_eligible``）を正とし、そのうえで**保存された列から**同じ下限を
    確かめ直す（二重の fail-closed。指紋の書式に依存しないよう、指紋の文字列はパースしない）:

    - ``level`` が外枠、``rule_version`` が現在の版、指紋が空でない。
    - ``member_steps`` の件数が成員の下限以上。
    - ``member_steps`` のうち ``generic`` でなく ``edge_type`` が空でない step の
      ``edge_type`` が、工程の型の種類の下限以上（``process_verbs`` は表示用の訳語で、
      汎用の工程も訳されて並び得るので判定には使わない）。
    """
    if not module.get("identity_eligible"):
        return False
    if module.get("level") != level_outer or module.get("rule_version") != rule_version:
        return False
    if not _clean(module.get("structure_fingerprint")):
        return False
    members = [m for m in module.get("member_steps") or () if isinstance(m, dict)]
    if len(members) < min_members:
        return False
    kinds = {
        _clean(m.get("edge_type"))
        for m in members
        if not m.get("generic") and _clean(m.get("edge_type"))
    }
    return len(kinds) >= min_kinds


def load_outer_modules(session: Any, document_id: str) -> list[dict]:
    """当該 document の live 外枠行（``knowledge_theory_modules_live``。基表は読まない）。"""
    rows = session.execute(
        sa_text(
            f"""
            SELECT {_MODULE_COLUMNS}
              FROM knowledge_theory_modules_live
             WHERE document_id = CAST(:document_id AS uuid)
               AND level = 'outer'
             ORDER BY created_at, id
            """
        ),
        {"document_id": document_id},
    ).fetchall()
    return [_row_to_module(row) for row in rows]


def load_structural_twins(
    session: Any, *, document_id: str, rule_version: str, fingerprints: list[str]
) -> list[dict]:
    """他 document の live 外枠行で、指紋が完全一致し ``identity_eligible`` のもの。

    索引 ``idx_knowledge_theory_modules_fingerprint_live``（rule_version, structure_fingerprint）
    を使う。並びは ``(document_id, created_at, id)``（§13.8）。
    """
    keys = sorted({fp for fp in fingerprints if fp})
    if not keys:
        return []
    rows = session.execute(
        sa_text(
            f"""
            SELECT {_MODULE_COLUMNS}
              FROM knowledge_theory_modules_live
             WHERE document_id <> CAST(:document_id AS uuid)
               AND level = 'outer'
               AND identity_eligible
               AND rule_version = :rule_version
               AND structure_fingerprint = ANY(:fingerprints)
             ORDER BY document_id, created_at, id
            """
        ),
        {"document_id": document_id, "rule_version": rule_version, "fingerprints": keys},
    ).fetchall()
    return [_row_to_module(row) for row in rows]


def _linked_module_ids(session: Any, module_ids: list[str]) -> set[str]:
    """既に同一性リンク（状態を問わず）を持つ理論モジュール行の id（KR7）。

    状態を問わないのは、却下（``rejected``）された組を毎回作り直さないため
    （規則 ②③ の :func:`_linked_component_ids` と同型）。
    """
    keys = [mid for mid in module_ids if mid]
    if not keys:
        return set()
    rows = session.execute(
        sa_text(
            """
            SELECT DISTINCT instance_element_id
              FROM element_identity_links
             WHERE instance_element_type = :element_type
               AND instance_element_id = ANY(:ids)
            """
        ),
        {"element_type": ELEMENT_THEORY_MODULE, "ids": keys},
    ).fetchall()
    return {str(row[0]) for row in rows}


def structural_entry_name(process_verbs: Any) -> str:
    """構造エントリの名前（工程の型の訳語だけで組む = TM15）。"""
    verbs: list[str] = []
    for verb in process_verbs or ():
        text = _clean(verb)
        if text and text not in verbs:
            verbs.append(text)
        if len(verbs) >= STRUCTURAL_ENTRY_MAX_VERBS:
            break
    if not verbs:
        return STRUCTURAL_ENTRY_FALLBACK_NAME
    return "・".join(verbs) + STRUCTURAL_ENTRY_NAME_SUFFIX


def structural_entry_type(dominant_stage: Any) -> str:
    """主たる段階が理論の土台なら ``theory``、それ以外は ``method``（§13.4）。"""
    if _clean(dominant_stage) == STRUCTURAL_THEORY_STAGE:
        return schema.ENTRY_TYPE_THEORY
    return schema.ENTRY_TYPE_METHOD


def _module_element_ref(module: dict) -> ElementRef:
    """理論モジュール行の ElementRef（live ビューから読んだ行なので実在は確認済み）。"""
    ref = ElementRef(
        scope=SCOPE_DOCUMENT,
        element_type=ELEMENT_THEORY_MODULE,
        element_id=str(module["id"]),
        document_id=str(module["document_id"]),
    )
    ref.validate()
    return ref


def _get_structural_entry(candidate_key: str) -> tuple[bool, Optional[dict]]:
    """``(引けたか, 既存エントリ)``。引けなかったときは候補を作らない（fail-closed）。"""
    try:
        return True, library_store.get_entry_by_candidate_key(candidate_key)
    except Exception:  # noqa: BLE001
        logger.warning("structural entry lookup failed (non-fatal)", exc_info=True)
        return False, None


def _create_structural_entry(
    module: dict, partners: list[dict], candidate_key: str
) -> Optional[dict]:
    document_ids = [module["document_id"]]
    for partner in partners:
        if partner["document_id"] not in document_ids:
            document_ids.append(partner["document_id"])
    try:
        return library_store.create_entry(
            domain_key=schema.DOMAIN_KEY_UNASSIGNED,
            entry_type=structural_entry_type(module.get("dominant_stage")),
            name=structural_entry_name(module.get("process_verbs")),
            source_component_ids=[],
            source_document_ids=document_ids,
            review_status=schema.REVIEW_STATUS_CANDIDATE,
            mapping_justification=schema.JUSTIFICATION_STRUCTURAL,
            candidate_key=candidate_key,
        )
    except Exception:  # noqa: BLE001 — 1 件作れなくても他の候補は残す
        logger.warning("failed to create structural candidate entry (non-fatal)", exc_info=True)
        return None


def _link_module(module: dict, entry_id: str) -> Optional[dict]:
    """理論モジュール → 構造エントリの同一性リンク候補（既存行があればそのまま返る = P4）。"""
    try:
        return _identity_links.create_candidate(
            _module_element_ref(module),
            entry_id,
            local_expression={"name": module.get("visual_label") or ""},
            reason=STRUCTURAL_LINK_REASON,
            mapping_justification=schema.JUSTIFICATION_STRUCTURAL,
        )
    except Exception:  # noqa: BLE001 — 1 本作れなくても他の候補は残す
        logger.warning(
            "failed to create theory module identity link candidate (non-fatal)",
            exc_info=True,
        )
        return None


def run_structural_module_rule(session: Any, *, document_id: str, limit: int) -> dict:
    """規則 ⑤ を実行する（決定論・非LLM・embedding 0 回）。

    Returns:
        ``{"module_entries_created", "module_links_created", "coverage_modules"}``。
        ``coverage_modules`` の ``population`` は母集合（候補の対象の外枠行）の行数。
        **教員 UI へ出す数値ではない**（stage_outputs の中の取りこぼし報告）。
    """
    from episteme_graph.agents.coverage_report import build_coverage_report

    rule_version, level_outer, min_members, min_kinds = _module_rule_constants()
    population_rows = [
        module
        for module in load_outer_modules(session, document_id)
        if module_meets_identity_floor(
            module,
            rule_version=rule_version,
            level_outer=level_outer,
            min_members=min_members,
            min_kinds=min_kinds,
        )
    ]
    population = len(population_rows)
    reasons: list[str] = []
    entries_created = 0
    links_created = 0
    processed = 0

    def _stats() -> dict:
        return {
            "module_entries_created": entries_created,
            "module_links_created": links_created,
            "coverage_modules": build_coverage_report(
                population=population,
                processed=processed,
                reasons=reasons,
                unit="theory_modules",
            ),
        }

    if not population_rows:
        return _stats()
    if limit <= 0:
        reasons.append("module_candidate_limit_is_zero")
        return _stats()

    twins = [
        twin
        for twin in load_structural_twins(
            session,
            document_id=document_id,
            rule_version=rule_version,
            fingerprints=[m["structure_fingerprint"] for m in population_rows],
        )
        if module_meets_identity_floor(
            twin,
            rule_version=rule_version,
            level_outer=level_outer,
            min_members=min_members,
            min_kinds=min_kinds,
        )
    ]
    twins_by_fingerprint: dict[str, list[dict]] = {}
    for twin in twins:
        twins_by_fingerprint.setdefault(twin["structure_fingerprint"], []).append(twin)

    linked = _linked_module_ids(
        session, [m["id"] for m in population_rows] + [t["id"] for t in twins]
    )

    for module in population_rows:
        used = entries_created + links_created
        if used >= limit:
            reasons.append("module_candidate_limit")
            break
        processed += 1
        if module["id"] in linked:
            continue
        partners = twins_by_fingerprint.get(module["structure_fingerprint"]) or []
        if not partners:
            continue
        unlinked_partners = [p for p in partners if p["id"] not in linked]

        candidate_key = schema.build_structural_candidate_key(module["structure_fingerprint"])
        looked_up, entry = _get_structural_entry(candidate_key)
        if not looked_up:
            continue
        if entry is not None and entry.get("review_status") == schema.REVIEW_STATUS_DISMISSED:
            # 教員が見送った構造は再提案しない（KR7 / LS3）。
            continue
        if entry is None and not unlinked_partners:
            continue

        # 予算: 新しいエントリ 1 + 当該モジュール 1 + 相手 n 本。相手は残りの予算で切る。
        remaining = limit - used - (1 if entry is None else 0) - 1
        if remaining < (1 if entry is None else 0):
            reasons.append("module_candidate_limit")
            break
        if len(unlinked_partners) > remaining:
            unlinked_partners = unlinked_partners[: max(remaining, 0)]
            if "module_candidate_limit" not in reasons:
                reasons.append("module_candidate_limit")
            # 相手を切り詰めたモジュールは「照合し終えた」に数えない（取りこぼしを
            # coverage_modules の truncated に正直に出す）。
            processed -= 1

        if entry is None:
            entry = _create_structural_entry(module, unlinked_partners, candidate_key)
            if entry is None:
                continue
            if entry.get("review_status") == schema.REVIEW_STATUS_CANDIDATE:
                entries_created += 1
        for target in [module, *unlinked_partners]:
            if target["id"] in linked:
                continue
            link = _link_module(target, entry["id"])
            if link is None:
                continue
            links_created += 1
            linked.add(target["id"])

    return _stats()


# ---------------------------------------------------------------------------
# 規則 ⑦ — 式の骨格の一致（shared_library_vision_design.md §4.3・§12）
# ---------------------------------------------------------------------------
# 規則 ⑥ は記号 → 概念（IK-0983）が既に使っているので、式の骨格の規則は ⑦ と呼ぶ。
#
# 当該 document の live な式（``knowledge_equations_live``）と他 document の live な式の
# 骨格（``core/library/equation_skeleton.py``）を突き合わせ、骨格のハッシュが一致し、
# 自明でなく（``is_substantial``）、**別の論文**（同じ論文の別の版を除く — CL3）のものを
# 候補にする: 式のエントリ（``entry_type='equation'``・``candidate_key = cand|eq|{digest}``・
# 仮の名前）1 行 + 同一性リンク候補（``instance_element_type='equation'``・
# ``mapping_justification='skeleton_match'``）。
#
# 不変条項の写像:
# - CL2 / KR2: 書くのは candidate のエントリとリンクだけ。
# - CL5 / KR4: 各リンクの evidence に一致の段（``stage='skeleton'``）・骨格の規則の版・
#   **その式自身の**記号 → プレースホルダの表を残す（対応表は同じエントリに結ばれた
#   見える行どうしをプレースホルダで突き合わせて読む。相手の論文の記号を自分の行に
#   焼き込まない = KR10）。数値が違うことは ``numbers_match`` で黙らずに言う。
# - CL6: 骨格の文字列・ハッシュ・複雑さの値は DTO・reason に出さない（digest は
#   candidate_key の中だけ）。
# - §10 の threshold-reused-across-regimes: 復元由来（PDF から AI が復元した式）は候補に
#   してよいが、evidence に ``reconstructed: true`` を運び、reason にも事実文を添える。
# - KR7 / CL9: DELETE なし。見送り済みのエントリ（同じ candidate_key）には再提案しない。
#   既にリンク（状態を問わず）を持つ式には新しいリンクを作らない。

#: 式のリンクに添える固定文（相手の論文の名前・式を入れない = KR10）。
EQUATION_SKELETON_LINK_REASON = (
    "別の論文の式と、記号を読み替えると同じ形になりました（骨格の一致）。"
)
#: 復元由来の式に添える一文（一致の根拠としては弱いことを言う）。
EQUATION_RECONSTRUCTED_NOTE = (
    "この式は PDF から復元した式なので、一致の根拠としては弱いものです。"
)
#: 一致した式どうしで数値（係数・次数の番号など）が違うときの一文。
EQUATION_NUMBERS_DIFFER_NOTE = "形は同じですが、式の中の数値は一致していません。"
#: evidence の一致の段（§4.3 の語彙。完全一致 = exact / 骨格の一致 = skeleton）。
MATCH_STAGE_EXACT = "exact"
MATCH_STAGE_SKELETON = "skeleton"

_LIVE_EQUATION_SQL = """
    SELECT document_id::text, agent_equation_id, latex, plain_text, label,
           defined_symbols, agent_payload
      FROM knowledge_equations_live
     WHERE {where}
       AND agent_equation_id IS NOT NULL
       AND btrim(agent_equation_id) <> ''
     ORDER BY document_id, created_at, id
"""


def _equation_is_reconstructed(payload: Any) -> bool:
    """復元由来の式か（判定の正本は ``learner_context_common.equation_latex_is_reconstructed``）。

    PDF の文字層を信用しない一律の印（``must_not_treat_as_source_extracted``）だけでは
    立てない（正本と同じ規律 — 印を付け過ぎる）。判定できなければ偽。
    """
    data = payload if isinstance(payload, dict) else schema.as_dict(payload)
    if not data:
        return False
    try:
        from core.learner_context_common import equation_latex_is_reconstructed

        return bool(equation_latex_is_reconstructed(data))
    except Exception:  # noqa: BLE001 — 判定できない印は付けない（表示は止めない）
        return False


def _equation_row(row: Any) -> dict:
    from core.library import equation_skeleton as _es

    payload = _row_at(row, 6)
    if isinstance(payload, str):
        import json

        try:
            payload = json.loads(payload)
        except ValueError:
            payload = {}
    defined = schema.as_list(_row_at(row, 5))
    defined_symbol = ""
    for item in defined:
        if isinstance(item, str) and item.strip():
            defined_symbol = item.strip()
            break
        if isinstance(item, dict):
            text = _clean(item.get("symbol") or item.get("canonical_symbol") or item.get("name"))
            if text:
                defined_symbol = text
                break
    tiers = _es.tiered_skeletons(_row_at(row, 2), _row_at(row, 3))
    result = tiers["skeleton"]
    return {
        "document_id": str(_row_at(row, 0) or ""),
        "equation_id": str(_row_at(row, 1) or ""),
        "latex": str(_row_at(row, 2) or ""),
        "plain_text": str(_row_at(row, 3) or ""),
        "label": str(_row_at(row, 4) or ""),
        "defined_symbol": defined_symbol,
        "payload": payload if isinstance(payload, dict) else {},
        "skeleton": result,
        "tiers": tiers,
        "substantial": _es.is_substantial(result),
        # §12.5: 右辺が係数つきの和だけの式（``P = P_1 + P_2``）は式全体の段の一致に使わない。
        "generic_whole": _es.is_generic_equation(_row_at(row, 2), _row_at(row, 3)),
    }


def _equation_subexpressions(eq: dict) -> list:
    """式の部分式（遅延・記憶。大きい順）。"""
    if "subs" not in eq:
        from core.library import equation_skeleton as _es

        eq["subs"] = _es.subexpressions(eq["latex"], eq["plain_text"])
    return eq["subs"]


def load_live_equations(session: Any, *, document_id: str, others: bool) -> list[dict]:
    """live な式（``others=False`` は当該 document、``True`` は他 document）と骨格。"""
    where = (
        "document_id <> CAST(:document_id AS uuid)"
        if others
        else "document_id = CAST(:document_id AS uuid)"
    )
    rows = session.execute(
        sa_text(_LIVE_EQUATION_SQL.format(where=where)), {"document_id": document_id}
    ).fetchall()
    out: list[dict] = []
    for row in rows:
        if len(row) < 4:
            continue
        mine = str(row[0] or "") == document_id
        if mine == others:  # SQL の条件を Python でも確かめる（二重の fail-closed）
            continue
        out.append(_equation_row(row))
    return out


def load_all_live_equations(session: Any) -> list[dict]:
    """コーパスの live な式すべて（規則 ⑦ の全体の導出。並び順は導出側が決める）。"""
    rows = session.execute(sa_text(_LIVE_EQUATION_SQL.format(where="TRUE"))).fetchall()
    return [_equation_row(row) for row in rows if len(row) >= 4]


def load_component_equation_skeletons(
    session: Any, *, components: list[dict]
) -> dict[str, dict[str, dict]]:
    """``{component_id: {骨格の digest: 式の行}}``（規則 ③ の形の照合。自明な骨格は除く）。"""
    doc_ids = sorted({c["document_id"] for c in components if c.get("document_id")})
    refs = sorted({ref for c in components for ref in component_equation_refs(c)})
    if not doc_ids or not refs:
        return {}
    try:
        rows = session.execute(
            sa_text(
                _LIVE_EQUATION_SQL.format(
                    where="document_id = ANY(CAST(:document_ids AS uuid[])) "
                    "AND agent_equation_id = ANY(:refs)"
                )
            ),
            {"document_ids": doc_ids, "refs": refs},
        ).fetchall()
    except Exception:  # noqa: BLE001 — 形が引けなければ規則 ③ は候補を作らない（CL4）
        logger.warning("component equation skeleton lookup failed (non-fatal)", exc_info=True)
        return {}
    by_key: dict[tuple[str, str], dict] = {}
    for row in rows:
        eq = _equation_row(row)
        if eq["substantial"]:
            by_key[(eq["document_id"], eq["equation_id"])] = eq
    out: dict[str, dict[str, dict]] = {}
    for component in components:
        table: dict[str, dict] = {}
        for ref in component_equation_refs(component):
            eq = by_key.get((component["document_id"], ref))
            if eq is not None and eq["skeleton"].digest not in table:
                table[eq["skeleton"].digest] = eq
        if table:
            out[component["id"]] = table
    return out


def _side_evidence(
    eq: dict,
    result: Any,
    *,
    tier: str,
    numbers_match: bool,
    subexpression: str = "",
) -> dict:
    """1 つの式の側の根拠（**その式自身の**記号表・部分式だけ = KR10）。"""
    from core.library import equation_skeleton as _es

    evidence = {
        "basis": "skeleton",
        "match_tier": tier,
        "match_tier_label": schema.EQUATION_MATCH_TIER_LABELS.get(tier, ""),
        # §4.3 の 3 段の語彙（前の版の evidence と読み合わせる）: 完全一致 / 骨格の一致。
        "stage": MATCH_STAGE_EXACT if tier == schema.MATCH_TIER_EXACT_FORM else MATCH_STAGE_SKELETON,
        "skeleton_rule_version": _es.SKELETON_RULE_VERSION,
        "equation_id": eq["equation_id"],
        "equation_label": _equation_display(
            (eq["document_id"], eq["equation_id"], eq["latex"], eq["plain_text"], eq["label"])
        ),
        "symbols": [{"placeholder": p, "symbol": o} for o, p in result.symbols],
        "indices": [{"placeholder": p, "symbol": o} for o, p in result.indices],
        "numbers_match": bool(numbers_match),
        "reconstructed": _equation_is_reconstructed(eq["payload"]),
    }
    if subexpression:
        evidence["subexpression"] = subexpression[:EQUATION_SUBEXPRESSION_EVIDENCE_MAX_CHARS]
    return evidence


#: evidence に載せる部分式の書き方の長さ（全文は載せない）。
EQUATION_SUBEXPRESSION_EVIDENCE_MAX_CHARS = 200
#: 部分式の段の仮の名前に載せる部分式の長さ。
EQUATION_SUBEXPRESSION_NAME_MAX_CHARS = 60


def _match_evidence(
    a: dict,
    b: dict,
    *,
    tier: str,
    ra: Any = None,
    rb: Any = None,
    sub_a: str = "",
    sub_b: str = "",
    narrowed_by_proximity: bool = False,
) -> dict:
    """一致した 2 式の根拠（``{"a", "b", "tier", "provisional_name"}``）。

    ``ra`` / ``rb`` はその段の骨格の結果（省略時は段 1 の骨格）。段 1 で記号名・数値まで
    同じなら段を ``exact_form`` に上げる。
    """
    from core.library import equation_skeleton as _es

    ra = ra if ra is not None else a["skeleton"]
    rb = rb if rb is not None else b["skeleton"]
    corr = _es.symbol_correspondence(ra, rb)
    if tier == schema.MATCH_TIER_SKELETON and corr["matched"] and not corr["renamed"]:
        tier = schema.MATCH_TIER_EXACT_FORM if corr["numbers_match"] else tier
    ev_a = _side_evidence(a, ra, tier=tier, numbers_match=corr["numbers_match"], subexpression=sub_a)
    ev_b = _side_evidence(b, rb, tier=tier, numbers_match=corr["numbers_match"], subexpression=sub_b)
    if narrowed_by_proximity:
        ev_a["narrowed_by"] = ev_b["narrowed_by"] = "chunk_proximity"
    if tier == schema.MATCH_TIER_SUBEXPRESSION and sub_a:
        name = (
            f"{_es.PROVISIONAL_NAME_PREFIX}部分式 "
            f"{sub_a[:EQUATION_SUBEXPRESSION_NAME_MAX_CHARS]} の形"
        )
    else:
        name = _es.provisional_entry_name(ra, a["defined_symbol"])
    return {"a": ev_a, "b": ev_b, "tier": tier, "provisional_name": name}


def _skeleton_evidence(a: dict, b: dict, *, narrowed_by_proximity: bool = False) -> dict:
    """段 1（骨格の一致）の根拠（規則 ③ の近傍 + 骨格の一致で使う）。"""
    return _match_evidence(
        a, b, tier=schema.MATCH_TIER_SKELETON, narrowed_by_proximity=narrowed_by_proximity
    )


def _equation_link_reason(evidence: dict) -> str:
    tier = str(evidence.get("match_tier") or schema.MATCH_TIER_SKELETON)
    parts = [schema.EQUATION_MATCH_TIER_REASONS.get(tier, EQUATION_SKELETON_LINK_REASON)]
    if not evidence.get("numbers_match") and tier != schema.MATCH_TIER_EXACT_FORM:
        parts.append(EQUATION_NUMBERS_DIFFER_NOTE)
    if evidence.get("reconstructed"):
        parts.append(EQUATION_RECONSTRUCTED_NOTE)
    return "".join(parts)


def _equation_element_ref(eq: dict) -> ElementRef:
    """式の ElementRef（element_id は agent の式 ID・document_id 必須 = W層の規約）。"""
    from core.deliberation.schema import ELEMENT_EQUATION

    ref = ElementRef(
        scope=SCOPE_DOCUMENT,
        element_type=ELEMENT_EQUATION,
        element_id=eq["equation_id"],
        document_id=eq["document_id"],
    )
    ref.validate()
    return ref


def _linked_equation_keys(session: Any, document_ids: list[str]) -> set[tuple[str, str]]:
    """既に同一性リンク（状態を問わず）を持つ ``(document_id, 式 ID)``（KR7）。"""
    keys = sorted({d for d in document_ids if d})
    if not keys:
        return set()
    rows = session.execute(
        sa_text(
            """
            SELECT instance_document_id::text, instance_element_id
              FROM element_identity_links
             WHERE instance_element_type = 'equation'
               AND instance_document_id::text = ANY(:document_ids)
            """
        ),
        {"document_ids": keys},
    ).fetchall()
    return {(str(row[0] or ""), str(row[1] or "")) for row in rows}


def _create_equation_entry(
    *, domain_key: str, eq: dict, partners: list[dict], candidate_key: str, name: str
) -> Optional[dict]:
    document_ids = [eq["document_id"]]
    for partner in partners:
        if partner["document_id"] not in document_ids:
            document_ids.append(partner["document_id"])
    try:
        return library_store.create_entry(
            domain_key=domain_key,
            entry_type=schema.ENTRY_TYPE_EQUATION,
            name=name,
            source_component_ids=[],
            source_document_ids=document_ids,
            review_status=schema.REVIEW_STATUS_CANDIDATE,
            mapping_justification=schema.JUSTIFICATION_SKELETON,
            candidate_key=candidate_key,
        )
    except Exception:  # noqa: BLE001 — 1 件作れなくても他の候補は残す
        logger.warning("failed to create equation candidate entry (non-fatal)", exc_info=True)
        return None


def _link_equation(eq: dict, entry_id: str, evidence: dict) -> Optional[dict]:
    try:
        return _identity_links.create_candidate(
            _equation_element_ref(eq),
            entry_id,
            local_expression={"name": evidence.get("equation_label") or "", "notation": eq["latex"][:200]},
            evidence=[evidence],
            reason=_equation_link_reason(evidence),
            mapping_justification=schema.JUSTIFICATION_SKELETON,
        )
    except Exception:  # noqa: BLE001 — 1 本作れなくても他の候補は残す
        logger.warning("failed to create equation identity link candidate (non-fatal)", exc_info=True)
        return None


def _empty_equation_stats(*, reasons: list[str] | None = None) -> dict:
    from episteme_graph.agents.coverage_report import build_coverage_report

    return {
        "equation_entries_created": 0,
        "equation_links_created": 0,
        "coverage_equations": build_coverage_report(
            population=0, processed=0, reasons=list(reasons or []), unit="equations"
        ),
    }


#: 部分式の一致を候補にするか（§12.4 で採った。§12.5 で一般形を外す下限を足した）。
EQUATION_SUBEXPRESSION_ENABLED = True


def _create_group_entry(*, domain_key: str, group: Any) -> Optional[dict]:
    """式の集まりのエントリ（仮の名前・``summary`` に一致した形・``body`` に仮の印）。"""
    try:
        return library_store.create_entry(
            domain_key=domain_key,
            entry_type=schema.ENTRY_TYPE_EQUATION,
            name=group.name,
            summary=group.summary,
            body={
                "name_provisional": True,
                "matched_form_latex": group.matched_form_latex,
                "rule_version": _equation_groups.EQUATION_GROUP_RULE_VERSION,
            },
            source_component_ids=[],
            source_document_ids=sorted({eq["document_id"] for eq, _m, _f in group.members}),
            review_status=schema.REVIEW_STATUS_CANDIDATE,
            mapping_justification=schema.JUSTIFICATION_SKELETON,
            candidate_key=group.key,
        )
    except Exception:  # noqa: BLE001 — 1 件作れなくても他の候補は残す
        logger.warning("failed to create equation candidate entry (non-fatal)", exc_info=True)
        return None


def _group_member_evidence(eq: dict, match: Any, form: int, *, numbers_match: bool) -> dict:
    """集まりの 1 式の根拠（自分の側の記号表・部分式・形の番号だけ = KR10）。"""
    evidence = _side_evidence(
        eq, match.result, tier=match.tier, numbers_match=numbers_match, subexpression=match.text
    )
    evidence["form"] = form
    evidence["rule_version"] = _equation_groups.EQUATION_GROUP_RULE_VERSION
    evidence["name_provisional"] = True
    return evidence


def _exact_form_upgrade(group: Any) -> dict[str, tuple[str, bool]]:
    """``{式のキー: (段, 数値が一致)}``（同じ形の番号の式どうしで、記号名と数値まで同じなら
    ``exact_form`` に上げる）。"""
    from core.library import equation_skeleton as _es

    out: dict[str, tuple[str, bool]] = {}
    by_form: dict[int, list] = {}
    for eq, match, form in group.members:
        by_form.setdefault(form, []).append((eq, match))
    for members in by_form.values():
        first = members[0][1].result
        for eq, match in members:
            numbers_match = all(
                _es.symbol_correspondence(match.result, other.result)["numbers_match"]
                for _e, other in members
            )
            tier = match.tier
            if (
                tier == schema.MATCH_TIER_SKELETON
                and len(members) > 1
                and all(
                    not _es.symbol_correspondence(first, other.result)["renamed"]
                    for _e, other in members
                )
                and numbers_match
            ):
                tier = schema.MATCH_TIER_EXACT_FORM
            out[_equation_groups.equation_key(eq)] = (tier, numbers_match)
    return out


def _existing_equation_links(session: Any, document_ids: list[str]) -> dict[tuple[str, str], list[dict]]:
    """``{(document_id, 式 ID): [{entry_id, status, decided_by}]}``（式の同一性リンク）。"""
    keys = sorted({d for d in document_ids if d})
    if not keys:
        return {}
    rows = session.execute(
        sa_text(
            """
            SELECT instance_document_id::text, instance_element_id, shared_part_id::text,
                   status, decided_by::text, id::text, evidence
              FROM element_identity_links
             WHERE instance_element_type = 'equation'
               AND instance_document_id::text = ANY(:document_ids)
            """
        ),
        {"document_ids": keys},
    ).fetchall()
    out: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        if len(row) < 5:
            continue
        out.setdefault((str(row[0] or ""), str(row[1] or "")), []).append(
            {
                "entry_id": str(row[2] or ""),
                "status": str(row[3] or ""),
                "decided_by": row[4],
                "id": str(_row_at(row, 5) or ""),
                "evidence": schema.as_list(_row_at(row, 6)),
            }
        )
    return out


def derive_corpus_equation_groups(session: Any) -> tuple[list, bool]:
    """コーパス全体の式の集まり（読み出し + 純関数の導出）と「一般形を外したか」。"""
    from core.library import equation_skeleton as _es

    documents = _equation_groups.load_document_identities(session)
    paper_of = _equation_groups.paper_keys(documents, same_paper)
    equations = load_all_live_equations(session)
    skipped_generic = False

    def subexpressions_of(eq: dict) -> list:
        nonlocal skipped_generic
        if not EQUATION_SUBEXPRESSION_ENABLED:
            return []
        if "subs" not in eq:
            subs, skipped = _es.subexpressions_with_report(eq["latex"], eq["plain_text"])
            eq["subs"] = subs
            skipped_generic = skipped_generic or skipped
        return eq["subs"]

    groups = _equation_groups.derive_equation_groups(
        equations,
        paper_of=paper_of,
        subexpressions_of=subexpressions_of,
        is_substantial=_es.is_substantial,
        is_reconstructed=lambda eq: _equation_is_reconstructed(eq["payload"]),
        readable=_es.readable_symbol,
    )
    info = getattr(session, "info", None)
    if isinstance(info, dict):
        # 現れ方の候補（§12.9）が同じ式の表・部分式を読み直さないための記憶（このセッションの間だけ）。
        info[_CORPUS_INFO_KEY] = (equations, paper_of, subexpressions_of)
    return groups, skipped_generic


_CORPUS_INFO_KEY = "library_equation_corpus"

#: 現れ方の候補（§12.9）のリンクの理由に足す一文。
EQUATION_ATTACH_NOTE = "この部品に結ばれている式と同じ形のため、新しい論文での現れ方の候補にしました。"

_ATTACH_LINKS_SQL = """
    SELECT l.shared_part_id::text, l.instance_document_id::text, l.instance_element_id,
           l.status, l.decided_by::text, l.evidence, e.review_status, e.status, e.entry_type,
           e.candidate_key, l.id::text
      FROM element_identity_links l
      JOIN library_entries e ON e.id = l.shared_part_id
     WHERE l.instance_element_type = 'equation'
"""


def derive_corpus_entry_attachments(session: Any, groups: list) -> list:
    """成立済みのエントリへの現れ方の候補（コーパス全体・§12.9）。読めなければ空（fail-soft）。"""
    from core.library import equation_skeleton as _es

    info = getattr(session, "info", None)
    cached = info.get(_CORPUS_INFO_KEY) if isinstance(info, dict) else None
    if cached is None:
        documents = _equation_groups.load_document_identities(session)
        paper_of = _equation_groups.paper_keys(documents, same_paper)
        equations = load_all_live_equations(session)

        def subexpressions_of(eq: dict) -> list:
            if not EQUATION_SUBEXPRESSION_ENABLED:
                return []
            if "subs" not in eq:
                eq["subs"], _skipped = _es.subexpressions_with_report(eq["latex"], eq["plain_text"])
            return eq["subs"]
    else:
        equations, paper_of, subexpressions_of = cached
    group_keys = {g.key for g in groups}
    rows = session.execute(sa_text(_ATTACH_LINKS_SQL)).fetchall()
    entry_links: dict[str, list[dict]] = {}
    equation_links: dict[str, list[dict]] = {}
    form_links: list[dict] = []
    for row in rows:
        if len(row) < 11:
            continue
        link = {
            "entry_id": str(row[0] or ""),
            "document_id": str(row[1] or ""),
            "equation_id": str(row[2] or ""),
            "status": str(row[3] or ""),
            "decided_by": row[4],
            "evidence": schema.as_list(row[5]),
            "id": str(row[10] or ""),
        }
        equation_links.setdefault(f"{link['document_id']}|{link['equation_id']}", []).append(link)
        entry_review, entry_status, entry_type, candidate_key = (
            str(row[6] or ""), str(row[7] or ""), str(row[8] or ""), str(row[9] or "")
        )
        if entry_type != schema.ENTRY_TYPE_EQUATION or entry_status != "active":
            continue
        if entry_review not in (schema.REVIEW_STATUS_CONFIRMED, schema.REVIEW_STATUS_CANDIDATE):
            continue
        if (
            entry_review == schema.REVIEW_STATUS_CANDIDATE
            and candidate_key.startswith("cand|eq|")
            and candidate_key not in group_keys
        ):
            continue  # いまの導出が出さない機械の集まり（この段の最後に整理される）
        entry_links.setdefault(link["entry_id"], []).append(link)
        form_links.append(link)
    by_key = {_equation_groups.equation_key(eq): eq for eq in equations}
    forms = _equation_groups.entry_forms(
        form_links, equations=by_key, subexpressions_of=subexpressions_of, is_substantial=_es.is_substantial
    )
    return _equation_groups.derive_entry_attachments(
        equations,
        forms=forms,
        paper_of=paper_of,
        entry_links=entry_links,
        equation_links=equation_links,
        subexpressions_of=subexpressions_of,
        is_substantial=_es.is_substantial,
        is_reconstructed=lambda eq: _equation_is_reconstructed(eq["payload"]),
    )


def run_equation_skeleton_rule(
    session: Any, *, document_id: str, limit: int, domain_key: str = ""
) -> dict:
    """規則 ⑦ を実行する（決定論・非LLM・embedding 0 回・§12.5 の r10）。

    コーパス全体の式の集まりを毎回同じ規則で導出し（:mod:`core.library.equation_groups`）、
    **当該 document を含む集まり**のエントリと、代表の式（1 論文 1 式）の同一性リンクを確保する。
    そのあと、いまの導出が出さない誰も判断していない機械由来の式の候補を倒す（行は消さない）。
    どの教材から流しても、全教材を流し終えた状態は同じになる。

    上限 ``limit`` は**集まりの数**で数える（1 つの集まり = エントリ 1 + リンク数本）。

    Returns:
        ``{"equation_entries_created", "equation_links_created", "coverage_equations",
        "equation_generic_forms_skipped", "equation_candidates_retired"}``（真偽と件数は内部報告。
        画面に数値を出さない）。
    """
    from episteme_graph.agents.coverage_report import build_coverage_report

    groups, skipped_generic = derive_corpus_equation_groups(session)
    mine = [g for g in groups if any(eq["document_id"] == document_id for eq, _m, _f in g.members)]
    population = len(mine)
    reasons: list[str] = []
    entries_created = 0
    links_created = 0
    processed = 0
    retired = {"entries_retired": False, "links_retired": False}
    attached_created = False

    def _stats() -> dict:
        return {
            "equation_attached_to_existing_entries": bool(attached_created),
            "equation_entries_created": entries_created,
            "equation_links_created": links_created,
            "coverage_equations": build_coverage_report(
                population=population, processed=processed, reasons=reasons, unit="equation_groups"
            ),
            "equation_generic_forms_skipped": bool(skipped_generic),
            "equation_candidates_retired": bool(
                retired["entries_retired"] or retired["links_retired"]
            ),
        }

    if limit <= 0:
        if mine:
            reasons.append("equation_candidate_limit_is_zero")
        return _stats()

    existing = _existing_equation_links(
        session, sorted({eq["document_id"] for g in mine for eq, _m, _f in g.members})
    )
    domain_cache: dict[str, str] = {document_id: domain_key or schema.DOMAIN_KEY_UNASSIGNED}
    for group in mine:
        if processed >= limit:
            reasons.append("equation_candidate_limit")
            break
        processed += 1
        try:
            entry = library_store.get_entry_by_candidate_key(group.key)
        except Exception:  # noqa: BLE001 — 引けなければ作らない（fail-closed）
            logger.warning("equation entry lookup failed (non-fatal)", exc_info=True)
            continue
        if entry is not None and entry.get("review_status") == schema.REVIEW_STATUS_DISMISSED:
            if not _equation_groups.is_machine_retired_entry(entry):
                continue  # 教員が見送った集まりは再提案しない（KR7）
            _equation_groups.revive_entry(session, entry["id"])
        blocked = {
            _equation_groups.equation_key(eq)
            for eq, _m, _f in group.members
            if any(
                l["status"] == "confirmed" and (entry is None or l["entry_id"] != entry["id"])
                for l in existing.get((eq["document_id"], eq["equation_id"]), [])
            )
        }
        if entry is None and len(group.members) - len(blocked) < 2:
            continue  # 結べる式が 1 論文しか残らない集まりは立てない
        if entry is None:
            entry = _create_group_entry(
                domain_key=group_domain_key(
                    session,
                    sorted({eq["document_id"] for eq, _m, _f in group.members}),
                    cache=domain_cache,
                ),
                group=group,
            )
            if entry is None:
                continue
            if entry.get("review_status") == schema.REVIEW_STATUS_CANDIDATE:
                entries_created += 1
        tiers = _exact_form_upgrade(group)
        for eq, match, form in group.members:
            key = (eq["document_id"], eq["equation_id"])
            links = existing.get(key, [])
            if _equation_groups.equation_key(eq) in blocked:
                continue  # 人が別の式の部品に確定した式には新しい候補を足さない
            own = [l for l in links if l["entry_id"] == entry["id"]]
            tier, numbers_match = tiers.get(_equation_groups.equation_key(eq), (match.tier, True))
            match_for_link = type(match)(tier=tier, result=match.result, text=match.text)
            evidence = _group_member_evidence(eq, match_for_link, form, numbers_match=numbers_match)
            if own:
                if _equation_groups.is_machine_retired_link(own[0]) and own[0].get("id"):
                    _equation_groups.revive_link(session, own[0]["id"])
                continue
            created = _link_equation(eq, entry["id"], evidence)
            if created is None:
                continue
            if _equation_groups.is_machine_retired_link(created):
                _equation_groups.revive_link(session, created["id"])
            elif created.get("status") == "candidate":
                links_created += 1
    try:
        attachments = derive_corpus_entry_attachments(session, groups)
    except Exception:  # noqa: BLE001 — 現れ方の候補が作れなくても集まりの候補は残す
        logger.warning("equation entry attachments failed (non-fatal)", exc_info=True)
        attachments = []
    for attachment in attachments:
        if attachment.eq["document_id"] != document_id:
            continue
        evidence = _side_evidence(
            attachment.eq,
            attachment.result,
            tier=attachment.tier,
            numbers_match=True,
            subexpression=attachment.text,
        )
        evidence[_equation_groups.ATTACHED_TO_ENTRY_KEY] = True
        evidence["rule_version"] = _equation_groups.EQUATION_GROUP_RULE_VERSION
        try:
            created = _identity_links.create_candidate(
                _equation_element_ref(attachment.eq),
                attachment.entry_id,
                local_expression={
                    "name": evidence.get("equation_label") or "",
                    "notation": attachment.eq["latex"][:200],
                },
                evidence=[evidence],
                reason=_equation_link_reason(evidence) + EQUATION_ATTACH_NOTE,
                mapping_justification=schema.JUSTIFICATION_SKELETON,
            )
        except Exception:  # noqa: BLE001 — 1 本作れなくても他の候補は残す
            logger.warning("equation attachment link failed (non-fatal)", exc_info=True)
            continue
        if not created:
            continue
        if _equation_groups.is_machine_retired_link(created) and created.get("id"):
            _equation_groups.revive_link(session, created["id"])
        elif created.get("status") == "candidate":
            links_created += 1
            attached_created = True
    retired = _equation_groups.retire_unproduced(
        session, groups, attached=_equation_groups.attachment_link_keys(attachments)
    )
    return _stats()
