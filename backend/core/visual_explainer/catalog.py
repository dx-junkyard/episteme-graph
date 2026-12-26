"""論文の図解 — 絵の部品ライブラリの目録（サーバが正本）。

契約: 絵の部品ライブラリ（設計書 ``docs/features/paper_visual_explainer_design.md`` §20）。図解のために作った
絵の部品（絵の型 32 種 + 文の箱 6 種 + 絵に重ねる札）を、図解の機能の外からも「何があるかを目録で知り、仕様を
渡して描ける」部品集にする。挙動は変えない（既存の図解・動画・学習画面は従来どおり）。

``build_catalog(language="ja")`` は schema / targets / label_vocab / prompt から**導出**する（手書きの二重管理を
しない）。見本の仕様の正本は同じディレクトリの ``catalog_samples.json``（全見本が validator を通ることをテストが
固定する）。

手法のカードの下絵（30 型・``core/method_cards/sketch_catalog.py``）は ``sketches`` に合流する。仕様の形が違うので
``types`` には混ぜない（``method_cards_design.md`` §24 SK2）。``groups`` に ``sketch`` を足す。

FastAPI / sqlalchemy / LLM を import しない純関数（読み取りのみ・DB 非アクセス）。
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from core import label_vocab as label_vocab_mod
from core.label_vocab import (
    PLATE_OVERLAY_TAG_LABELS,
    PLATE_ROLE_LABELS,
    PLATE_SECTION_LABELS,
    PLATE_TYPE_LABELS,
)
from core.method_cards import sketch_catalog
from core.visual_explainer import schema
from core.visual_explainer.targets import PICTURE_KEY_SHAPES

#: 見本の仕様の正本。
SAMPLES_PATH = Path(__file__).with_name("catalog_samples.json")

GROUP_TEXT = "text"
GROUP_CHART = "chart"
GROUP_SPACE = "space"
GROUP_MATTER = "matter"
#: 目録のグループ（文の箱 / 量の模式図 / 空間・宇宙 / 粒子・装置・立体の面）。
GROUPS: tuple[str, ...] = (GROUP_TEXT, GROUP_CHART, GROUP_SPACE, GROUP_MATTER)
GROUP_LABELS: dict[str, str] = {
    GROUP_TEXT: "文の箱",
    GROUP_CHART: "量の模式図",
    GROUP_SPACE: "空間・宇宙",
    GROUP_MATTER: "粒子・装置・立体の面",
}

#: 舞台（16:9 の動画）で横長の配置（``_pp_layout === "wide"``）を持つ型。描画側の宣言
#: （``registerPicture(type, fn, {group, wide: true})``）との一致はテストが固定する。
WIDE_LAYOUT_TYPES: frozenset[str] = frozenset({
    "curved_space", "expanding_grid", "structure_web", "sightline_distortion", "point_tuples", "sky_shells",
    "clump_anatomy", "worldlines", "structure_growth", "question_fork",
    "particle_decay", "projection_shadow", "model_knobs",
    "elimination",
})

#: 型の目安（RULE_OBJECT_IMAGE_GUIDE など）に載らない型の「何を見せたいときに選ぶか」。
#: 対象の像の型の目安は prompt の ``RULE_OBJECT_IMAGE_GUIDE`` から導く（:func:`object_image_use_when`）。
USE_WHEN_EXTRA: dict[str, str] = {
    "glance": "問い・やり方・分かったことを 3 区画の文でまとめたいとき（札付きのまとめが作れないときだけ）",
    "chain": "入口から出口までの手順を文の流れで並べたいとき（ほかの絵の型で描けないときだけ）",
    "lanes": "使うもの → 決まるもの → 残るもの → 得られる関係、の段取りを並べたいとき",
    "comparison": "場合ごとに何が決まっていて何が動くかを表で並べたいとき",
    "range": "数値の範囲と、それが成り立つ条件を示したいとき",
    "premises": "結果が拠っている仮定を並べたいとき（限界を絵と札で描けないときだけ）",
    "scene": "何を観測し何を数にするかを、対象の像で描けないときの舞台",
    "peaks": "位置や幅の比較（分布の山の、ずれ・重なり・狭まり）",
    "plane_regions": "2 つの量の平面で、許される範囲の重なり・ずれ",
    "elimination": "ある量が式の組み合わせで打ち消されて消え、関係だけが残るとき",
    "scatter_pair": "なめらかな場と、そこから選ばれて見える点を並べたいとき",
    "dist_shape": "分布の形（片側への裾・裾の重さ）",
    "curve_window": "曲線のどの性質（形・位置・高さ・振動する成分）を読むか",
    "fraction_bars": "それぞれ別の量の割合（積み上げない）",
    "inflow": "中心へ流れ込む量と向きの偏りを比べたいとき",
    "rescaled_ruler": "同じ幅を 2 つの単位で測ると片方だけ伸び縮みするとき（距離の測り方）",
    "mix_separate": "性質の違う効果が 1 つの観測量に重なっていて、論文がそれを分ける手続を述べるとき",
    "scale_layers": "大小 2 つのスケールの関係（大きな波と、その上の小さな構造）",
}

#: 目安の文から型を拾うときの区切り。
_GUIDE_SEGMENT_RE = re.compile(r"(.+?)\s*→\s*(.+)")


def object_image_use_when() -> dict[str, str]:
    """``prompt.RULE_OBJECT_IMAGE_GUIDE`` の「何を見せたいか → 型」から、型 → 1 文を導く（二重に書かない）。"""
    from core.visual_explainer import prompt

    guide = prompt.RULE_OBJECT_IMAGE_GUIDE
    body = guide.split("。", 1)[1] if "。" in guide else guide
    out: dict[str, list[str]] = {}
    for segment in body.split("／"):
        match = _GUIDE_SEGMENT_RE.match(segment.strip().rstrip("。"))
        if not match:
            continue
        phrase, rhs = match.group(1).strip(), match.group(2)
        for plate_type in schema.PICTURE_PLATE_TYPES:
            if re.search(rf"(?<![a-z_]){re.escape(plate_type)}(?![a-z_])", rhs):
                out.setdefault(plate_type, []).append(phrase)
    return {t: "・".join(dict.fromkeys(v)) for t, v in out.items()}


def use_when_table() -> dict[str, str]:
    """全 38 型の「何を見せたいときに選ぶか」（目安の文から導いた分を優先し、足りない型は :data:`USE_WHEN_EXTRA`）。"""
    table = dict(USE_WHEN_EXTRA)
    table.update(object_image_use_when())
    return {t: table.get(t, "") for t in schema.PLATE_TYPES}


def group_of(plate_type: str) -> str:
    if plate_type in schema.TEXT_PLATE_TYPES:
        return GROUP_TEXT
    if plate_type in schema.SPACE_PLATE_TYPES:
        return GROUP_SPACE
    if plate_type in schema.MATTER_PLATE_TYPES:
        return GROUP_MATTER
    return GROUP_CHART


def per_video_limit(plate_type: str) -> int | None:
    """1 本に使ってよい枚数（validator / schema の上限の定数から）。決まっていない型は None。"""
    if plate_type == schema.PLATE_TYPE_QUESTION_FORK:
        return schema.MAX_QUESTION_FORK_PLATES
    if plate_type == schema.PLATE_TYPE_MODEL_KNOBS:
        return schema.MAX_MODEL_KNOBS_PLATES
    if plate_type == schema.PLATE_TYPE_FIELD_MAP:
        return schema.MAX_FIELD_MAP_PLATES
    if plate_type in schema.SINGLE_USE_PLATE_TYPES or plate_type == schema.PLATE_TYPE_SCENE:
        return 1
    if plate_type in (schema.PLATE_TYPE_GLANCE, schema.PLATE_TYPE_PREMISES):
        return 1
    if plate_type in schema.TEXT_PLATE_TYPES and plate_type != schema.PLATE_TYPE_RANGE:
        return schema.MAX_TEXT_BOX_PLATES
    if schema.is_picture_type(plate_type):
        return schema.MAX_SAME_TYPE_WITH_OVERLAY
    return None


@lru_cache(maxsize=1)
def load_samples() -> dict:
    """見本の正本（``catalog_samples.json``）。"""
    return json.loads(SAMPLES_PATH.read_text(encoding="utf-8"))


def sample_plates() -> list[dict]:
    """見本の図（深いコピー。呼び出し側が書き換えても正本のキャッシュは変わらない）。"""
    return copy.deepcopy(list(load_samples().get("plates") or []))


def picture_sample_plates() -> list[dict]:
    """絵の型の見本だけ（``tests/fixtures/visual_explainer/picture_plates.json`` はこの写し）。"""
    return [p for p in sample_plates() if schema.is_picture_type(p.get("plate_type"))]


def catalog_version() -> str:
    """schema の語彙（型・役割・区画・札・各型の欄名）と下絵の契約から作る短い版文字列。"""
    parts = [
        ",".join(schema.PLATE_TYPES),
        ",".join(schema.PLATE_ROLES),
        ",".join(schema.PLATE_SECTIONS),
        ",".join(schema.OVERLAY_KINDS + schema.OVERLAY_TAGS),
    ]
    for plate_type in schema.PLATE_TYPES:
        parts.append(plate_type + ":" + ",".join(sorted(schema.iter_field_names(schema.SPEC_MODELS[plate_type]))))
    # 手法のカードの下絵（§24 SK3）。契約が変われば版も変わる。
    parts.append("sketch:" + sketch_catalog.contract_fingerprint_material())
    return "pv-" + hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()[:10]


OVERLAY_NOTE = (
    "絵の型の図にだけ重ねられる札。scope は限界の図（扱った範囲の部品を covered、扱っていない範囲を outside）、"
    "pins はまとめの図（問い・やり方・分かったことを絵の部品に刺す）。target は部品のキー（空なら札だけ）。"
)


def build_catalog(language: str = "ja") -> dict:
    """目録（契約 §1 の形）。``language`` は将来の英語版のための口（いまは日本語だけ）。"""
    samples = {p["plate_type"]: p for p in sample_plates() if isinstance(p, dict) and p.get("plate_type")}
    use_when = use_when_table()
    types = []
    for plate_type in schema.PLATE_TYPES:
        model = schema.SPEC_MODELS[plate_type]
        sample = samples.get(plate_type) or {}
        types.append(
            {
                "plate_type": plate_type,
                "label": PLATE_TYPE_LABELS.get(plate_type, ""),
                "group": group_of(plate_type),
                "group_label": GROUP_LABELS[group_of(plate_type)],
                "is_picture": schema.is_picture_type(plate_type),
                "drawn": schema.PICTURE_DRAWN_CONTENT.get(plate_type, ""),
                "use_when": use_when.get(plate_type, ""),
                "cosmic": plate_type in schema.COSMIC_PLATE_TYPES,
                "particle": plate_type in schema.PARTICLE_PLATE_TYPES,
                "limits": {"per_video": per_video_limit(plate_type)},
                "fields": model.model_json_schema(),
                "keys": list(PICTURE_KEY_SHAPES.get(plate_type, ())),
                "supports_wide": plate_type in WIDE_LAYOUT_TYPES,
                "sample": {
                    "spec": sample.get("spec") or {},
                    "title": sample.get("title") or "",
                    "overlay": None,
                },
            }
        )
    overlay_samples = [
        {"plate_type": o.get("plate_type"), "title": o.get("title") or "", "spec": o.get("spec") or {},
         "overlay": o.get("overlay")}
        for o in copy.deepcopy(load_samples().get("overlay_samples") or [])
        if isinstance(o, dict)
    ]
    return {
        "version": catalog_version(),
        # 絵の型の図に必ず添える注記と、一般的な説明の帯の見出し（呼び出し側が renderPicture に渡す文言）。
        "schematic_notice": label_vocab_mod.PLATE_SCHEMATIC_NOTICE,
        "general_note_label": label_vocab_mod.PLATE_GENERAL_NOTE_LABEL,
        "language": "ja" if language != "en" else "en",
        "roles": [{"role": r, "label": PLATE_ROLE_LABELS.get(r, "")} for r in schema.PLATE_ROLES],
        "sections": [{"section": s, "label": PLATE_SECTION_LABELS.get(s, "")} for s in schema.PLATE_SECTIONS],
        "groups": [{"group": g, "label": GROUP_LABELS[g]} for g in GROUPS]
        + [{"group": sketch_catalog.GROUP_SKETCH, "label": sketch_catalog.GROUP_SKETCH_LABEL}],
        "overlay": {
            "kinds": list(schema.OVERLAY_KINDS),
            "tags": [{"tag": t, "label": PLATE_OVERLAY_TAG_LABELS.get(t, "")} for t in schema.OVERLAY_TAGS],
            "note": OVERLAY_NOTE,
            "samples": overlay_samples,
        },
        "types": types,
        # 手法のカードの下絵（30 型）。図解の絵の型とは仕様の形が違うので types に混ぜない（§24 SK2）。
        "sketches": sketch_catalog.build_sketch_catalog(),
    }


__all__ = [
    "GROUPS",
    "GROUP_LABELS",
    "SAMPLES_PATH",
    "USE_WHEN_EXTRA",
    "WIDE_LAYOUT_TYPES",
    "build_catalog",
    "catalog_version",
    "group_of",
    "load_samples",
    "object_image_use_when",
    "per_video_limit",
    "picture_sample_plates",
    "sample_plates",
    "use_when_table",
]
