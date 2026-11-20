"""論文の図解 — 図の部品のキー（動画の演出が「どこを見るか」を指す先）。

設計: ``docs/features/paper_visual_explainer_design.md`` §17.3。

``enumerate_targets(plate_type, spec)`` は図の仕様から部品を決定論で列挙する。キーは共有レンダラ
（``frontend/public/js/paper-plates.js``）が要素に付ける ``data-pp-key`` と同じ文字列で、演出を選ぶ AI には
「キーと、その部品に書いてある文字」の表として渡す（閉世界）。存在しない部品のキーは列挙しない。

FastAPI / sqlalchemy / LLM を import しない純関数。
"""

from __future__ import annotations

from typing import Any

from core.visual_explainer import schema

__all__ = ["PICTURE_KEY_SHAPES", "enumerate_targets", "key_shape", "overlay_targets", "target_keys"]


def _s(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _join(*parts: Any) -> str:
    return " / ".join(p for p in (_s(x) for x in parts) if p)


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _glance(spec: dict) -> list[dict]:
    return [{"key": k, "text": _s(spec.get(k))} for k in ("question", "approach", "finding") if _s(spec.get(k))]


def _chain(spec: dict) -> list[dict]:
    out = []
    for i, node in enumerate(_list(spec.get("nodes"))):
        node = _dict(node)
        out.append({"key": f"nodes/{i}", "text": _join(node.get("tag"), node.get("name"), node.get("line"))})
    return out


def _lanes(spec: dict) -> list[dict]:
    out = []
    for i, lane in enumerate(_list(spec.get("lanes"))):
        lane = _dict(lane)
        for j, cell in enumerate(_list(lane.get("cells"))):
            cell = _dict(cell)
            tiles = ", ".join(_s(_dict(t).get("text")) for t in _list(cell.get("tiles")) if _s(_dict(t).get("text")))
            out.append({"key": f"lanes/{i}/cells/{j}", "text": _join(lane.get("name"), cell.get("label"), tiles)})
        result = _dict(lane.get("result"))
        if _s(result.get("text")):
            out.append({"key": f"lanes/{i}/result", "text": _join(lane.get("name"), result.get("text"), result.get("note"))})
    tally = spec.get("tally")
    if isinstance(tally, dict) and _list(tally.get("terms")):
        terms = [_join(_dict(t).get("amount"), _dict(t).get("unit")) for t in _list(tally.get("terms"))]
        out.append({"key": "tally", "text": " ".join(t for t in terms if t)})
    formula = spec.get("formula")
    if isinstance(formula, dict) and _s(formula.get("latex")):
        out.append({"key": "formula", "text": _join(formula.get("label"), formula.get("latex"), formula.get("conditions"))})
    return out


def _comparison(spec: dict) -> list[dict]:
    out = []
    for i, row in enumerate(_list(spec.get("rows"))):
        row = _dict(row)
        out.append({"key": f"rows/{i}", "text": _join(row.get("name"), row.get("note"))})
    for j, col in enumerate(_list(spec.get("columns"))):
        out.append({"key": f"columns/{j}", "text": _s(_dict(col).get("latex"))})
    return out


def _range(spec: dict) -> list[dict]:
    out = []
    if isinstance(spec.get("box"), dict):
        out.append({"key": "box", "text": _s(spec.get("box_label")) or "範囲"})
    reference = spec.get("reference")
    if isinstance(reference, dict):
        out.append({"key": "reference", "text": _s(reference.get("label")) or "基準点"})
    for i, item in enumerate(_list(spec.get("excluded"))):
        out.append({"key": f"excluded/{i}", "text": _s(_dict(item).get("label"))})
    for i, cond in enumerate(_list(spec.get("conditions"))):
        cond = _dict(cond)
        out.append({"key": f"conditions/{i}", "text": _join(cond.get("term"), cond.get("text"))})
    return out


def _premises(spec: dict) -> list[dict]:
    out = []
    if _s(spec.get("lede")):
        out.append({"key": "lede", "text": _s(spec.get("lede"))})
    for i, item in enumerate(_list(spec.get("items"))):
        item = _dict(item)
        out.append({"key": f"items/{i}", "text": _join(item.get("title"), item.get("line"))})
    return out


# --- 絵の型（v2）。キーは契約 §2 の正本どおり（JS の data-pp-key と同じ文字列）。 --------------


def _indexed(spec: dict, field: str, *text_fields: str) -> list[dict]:
    out = []
    for i, item in enumerate(_list(spec.get(field))):
        item = _dict(item)
        out.append({"key": f"{field}/{i}", "text": _join(*(item.get(f) for f in text_fields))})
    return out


def _scene(spec: dict) -> list[dict]:
    return _indexed(spec, "items", "label", "line")


def _peaks(spec: dict) -> list[dict]:
    out = _indexed(spec, "peaks", "label")
    if spec.get("area_bars") is True:
        labels = ", ".join(_s(_dict(p).get("label")) for p in _list(spec.get("peaks")) if _s(_dict(p).get("label")))
        out.append({"key": "areas", "text": _join(spec.get("area_label"), labels) or "面積"})
    if _s(spec.get("reference_label")):
        out.append({"key": "reference", "text": _s(spec.get("reference_label"))})
    return out


def _plane_regions(spec: dict) -> list[dict]:
    out = _indexed(spec, "regions", "label")
    if _s(spec.get("marker_label")):
        out.append({"key": "marker", "text": _s(spec.get("marker_label"))})
    if _s(spec.get("overlap_label")):
        out.append({"key": "overlap", "text": _s(spec.get("overlap_label"))})
    return out


def _elimination(spec: dict) -> list[dict]:
    out = _indexed(spec, "tokens", "label")
    for i, step in enumerate(_list(spec.get("steps"))):
        out.append({"key": f"steps/{i}", "text": _s(step)})
    if _s(spec.get("result_label")):
        out.append({"key": "result", "text": _s(spec.get("result_label"))})
    return out


def _scatter_pair(spec: dict) -> list[dict]:
    out = []
    for side in ("left", "right"):
        if isinstance(spec.get(side), dict):
            out.append({"key": side, "text": _s(_dict(spec.get(side)).get("label"))})
    if _s(spec.get("link_label")):
        out.append({"key": "link", "text": _s(spec.get("link_label"))})
    return out


def _dist_shape(spec: dict) -> list[dict]:
    out = _indexed(spec, "shapes", "label")
    if spec.get("reference") is True:
        out.append({"key": "reference", "text": _s(spec.get("reference_label")) or "基準の山"})
    return out


def _curve_window(spec: dict) -> list[dict]:
    out = [{"key": "curve", "text": _join(spec.get("y_label"), spec.get("x_label"))}]
    out.extend(_indexed(spec, "features", "label"))
    if spec.get("variant") == "shape_changed":
        out.append({"key": "variant", "text": _s(spec.get("variant_label")) or "形を変えた曲線"})
    if _s(spec.get("readout_label")):
        out.append({"key": "readout", "text": _s(spec.get("readout_label"))})
    return out


def _fraction_bars(spec: dict) -> list[dict]:
    out = _indexed(spec, "bars", "label", "value_text")
    for i, cond in enumerate(_list(spec.get("conditions"))):
        out.append({"key": f"conditions/{i}", "text": _s(cond)})
    return out


def _inflow(spec: dict) -> list[dict]:
    return _indexed(spec, "panels", "label", "center_label", "effect_label")


def _rescaled_ruler(spec: dict) -> list[dict]:
    out = _indexed(spec, "rulers", "label")
    if _s(spec.get("link_label")):
        out.append({"key": "link", "text": _s(spec.get("link_label"))})
    return out


def _mix_separate(spec: dict) -> list[dict]:
    out = _indexed(spec, "sources", "label")
    out.append({"key": "mixed", "text": _s(spec.get("mixed_label"))})
    out.append({"key": "separator", "text": _s(spec.get("separator_label"))})
    out.extend(_indexed(spec, "outputs", "label"))
    return out


def _scale_layers(spec: dict) -> list[dict]:
    out = [
        {"key": "large", "text": _s(spec.get("large_label"))},
        {"key": "small", "text": _s(spec.get("small_label"))},
    ]
    if spec.get("window") is True:
        out.append({"key": "window", "text": _s(spec.get("window_label")) or "観測できる範囲"})
    if spec.get("effect") == "small_to_large":
        out.append({"key": "effect", "text": _s(spec.get("effect_label")) or "小さい側から大きい側への影響"})
    return out


# --- 絵の型（v3・対象の像）。キーは契約 pv_v3 の正本どおり（JS の data-pp-key と同じ文字列）。 -----


def _curved_space(spec: dict) -> list[dict]:
    out = [{"key": "surface", "text": _s(spec.get("surface_label"))}]
    out.extend(_indexed(spec, "bodies", "label"))
    if spec.get("path") not in (None, "none"):
        out.append({"key": "path", "text": _s(spec.get("path_label")) or "道筋"})
    if spec.get("compare_flat") is True:
        out.append({"key": "flat", "text": _s(spec.get("flat_label")) or "平らな空間"})
    return out


def _expanding_grid(spec: dict) -> list[dict]:
    out = _indexed(spec, "stages", "label")
    out.append({"key": "objects", "text": _s(spec.get("objects_label"))})
    if spec.get("wave") is True:
        out.append({"key": "wave", "text": _s(spec.get("wave_label")) or "光の波"})
    return out


def _structure_web(spec: dict) -> list[dict]:
    out = [{"key": "nodes", "text": _s(spec.get("node_label"))}]
    if _s(spec.get("filament_label")):
        out.append({"key": "filaments", "text": _s(spec.get("filament_label"))})
    if _s(spec.get("void_label")):
        out.append({"key": "voids", "text": _s(spec.get("void_label"))})
    if spec.get("observer") is True:
        out.append({"key": "observer", "text": _s(spec.get("observer_label")) or "見る人"})
    if _s(spec.get("box_label")):
        out.append({"key": "box", "text": _s(spec.get("box_label"))})
    return out


def _sightline_distortion(spec: dict) -> list[dict]:
    out = [
        {"key": "observer", "text": _s(spec.get("observer_label"))},
        {"key": "real", "text": _s(spec.get("real_label"))},
        {"key": "seen", "text": _s(spec.get("seen_label"))},
    ]
    if _s(spec.get("motion_label")):
        out.append({"key": "motion", "text": _s(spec.get("motion_label"))})
    effect = spec.get("effect")
    if effect in ("squashed", "both"):
        out.append({"key": "squashed", "text": _s(spec.get("squashed_label")) or "つぶれて見える"})
    if effect in ("stretched", "both"):
        out.append({"key": "stretched", "text": _s(spec.get("stretched_label")) or "伸びて見える"})
    return out


def _point_tuples(spec: dict) -> list[dict]:
    out = [{"key": "points", "text": _s(spec.get("points_label"))}]
    out.extend(_indexed(spec, "tuples", "label"))
    if spec.get("sightline") is True:
        out.append({"key": "sightline", "text": _s(spec.get("sightline_label")) or "視線の向き"})
    return out


def _nested_zoom(spec: dict) -> list[dict]:
    return _indexed(spec, "levels", "label")


def _sky_shells(spec: dict) -> list[dict]:
    out = [{"key": "observer", "text": _s(spec.get("observer_label"))}]
    out.extend(_indexed(spec, "shells", "label"))
    out.append({"key": "depth", "text": _s(spec.get("depth_label"))})
    if spec.get("wedge") is True:
        out.append({"key": "wedge", "text": _s(spec.get("wedge_label")) or "切り口"})
    return out


def _clump_anatomy(spec: dict) -> list[dict]:
    out = [{"key": "clump", "text": _s(spec.get("clump_label"))}]
    for key, field in (("core", "core_label"), ("members", "members_label"), ("surround", "surround_label")):
        if _s(spec.get(field)):
            out.append({"key": key, "text": _s(spec.get(field))})
    if spec.get("motion") not in (None, "none"):
        out.append({"key": "motion", "text": _s(spec.get("motion_label")) or "粒の動き"})
    return out


def _worldlines(spec: dict) -> list[dict]:
    out = [{"key": "background", "text": _s(spec.get("background_label")) or _join(spec.get("time_label"), spec.get("space_label"))}]
    out.extend(_indexed(spec, "bodies", "label"))
    if spec.get("exchange") not in (None, "none"):
        out.append({"key": "exchange", "text": _s(spec.get("exchange_label")) or "やりとり"})
    if spec.get("compare_flat") is True:
        out.append({"key": "flat", "text": _s(spec.get("flat_label")) or "平らな背景"})
    return out


def _particle_decay(spec: dict) -> list[dict]:
    out = []
    for c, channel in enumerate(_list(spec.get("channels"))):
        channel = _dict(channel)
        parent = _dict(channel.get("parent"))
        parts = ", ".join(_s(p) for p in _list(parent.get("parts")) if _s(p))
        out.append({"key": f"channels/{c}/parent", "text": _join(parent.get("label"), parts)})
        for i, product in enumerate(_list(channel.get("products"))):
            out.append({"key": f"channels/{c}/products/{i}", "text": _s(_dict(product).get("label"))})
        if _s(channel.get("via_label")):
            out.append({"key": f"channels/{c}/via", "text": _s(channel.get("via_label"))})
    if _s(spec.get("compare_label")):
        out.append({"key": "compare", "text": _s(spec.get("compare_label"))})
    return out


def _collision_event(spec: dict) -> list[dict]:
    out = [{"key": "center", "text": _s(spec.get("center_label"))}]
    out.extend(_indexed(spec, "layers", "label"))
    out.extend(_indexed(spec, "tracks", "label"))
    if spec.get("displaced") is True:
        out.append({"key": "displaced", "text": _s(spec.get("displaced_label")) or "離れた点から出る跡"})
    return out


def _apparatus(spec: dict) -> list[dict]:
    out = _indexed(spec, "callouts", "label", "line")
    if _s(spec.get("caption_label")):
        out.append({"key": "caption", "text": _s(spec.get("caption_label"))})
    return out


def _landscape_surface(spec: dict) -> list[dict]:
    out = [
        {"key": "surface", "text": _s(spec.get("surface_label"))},
        {"key": "ball", "text": _s(spec.get("ball_label"))},
    ]
    if _s(spec.get("height_label")):
        out.append({"key": "height", "text": _s(spec.get("height_label"))})
    if _s(spec.get("position_label")):
        out.append({"key": "position", "text": _s(spec.get("position_label"))})
    return out


def _projection_shadow(spec: dict) -> list[dict]:
    out = [
        {"key": "region", "text": _join(spec.get("kept_label"), spec.get("hidden_label"))},
        {"key": "shadow", "text": _s(spec.get("shadow_label"))},
    ]
    if _s(spec.get("true_label")):
        out.append({"key": "true", "text": _s(spec.get("true_label"))})
    if spec.get("shift") == "shifted":
        out.append({"key": "shift", "text": _s(spec.get("shift_label")) or "ずれ"})
    return out


def _mesh_scales(spec: dict) -> list[dict]:
    out = [
        {"key": "points", "text": _s(spec.get("points_label"))},
        {"key": "coarse", "text": _s(spec.get("coarse_label"))},
        {"key": "fine", "text": _s(spec.get("fine_label"))},
    ]
    strength = _s(spec.get("strength_label"))
    for i, bar in enumerate(_list(spec.get("bars"))):
        out.append({"key": f"bars/{i}", "text": _join(strength, _dict(bar).get("label"))})
    return out


def _fluid_response(spec: dict) -> list[dict]:
    out = _indexed(spec, "panels", "label", "line")
    if _s(spec.get("medium_label")):
        out.append({"key": "medium", "text": _s(spec.get("medium_label"))})
    return out


def _model_knobs(spec: dict) -> list[dict]:
    out = []
    for m, machine in enumerate(_list(spec.get("machines"))):
        machine = _dict(machine)
        out.append({"key": f"machines/{m}", "text": _s(machine.get("label"))})
        for i, knob in enumerate(_list(machine.get("knobs"))):
            out.append({"key": f"machines/{m}/knobs/{i}", "text": _join(machine.get("label"), _dict(knob).get("label"))})
    out.append({"key": "input", "text": _s(spec.get("input_label"))})
    out.append({"key": "output", "text": _s(spec.get("output_label"))})
    if _s(spec.get("compare_label")):
        out.append({"key": "compare", "text": _s(spec.get("compare_label"))})
    return out


def _structure_growth(spec: dict) -> list[dict]:
    out = _indexed(spec, "stages", "label")
    for v, variant in enumerate(_list(spec.get("variants"))):
        out.append({"key": f"variants/{v}", "text": _join(_dict(variant).get("label"), spec.get("time_label"))})
    if _s(spec.get("box_label")):
        out.append({"key": "box", "text": _s(spec.get("box_label"))})
    return out


def _field_map(spec: dict) -> list[dict]:
    out = [{"key": "field", "text": _s(spec.get("field_label"))}]
    if spec.get("probe") not in (None, "none"):
        out.append({"key": "probe", "text": _s(spec.get("probe_label")) or "坂を感じて動く粒"})
    if _s(spec.get("value_label")):
        out.append({"key": "value", "text": _s(spec.get("value_label"))})
    if spec.get("markers") == "points":
        out.append({"key": "markers", "text": _s(spec.get("markers_label")) or "値の高い所ほど密な点"})
    return out


def _question_fork(spec: dict) -> list[dict]:
    out = [{"key": "fact", "text": _join(spec.get("fact_label"), spec.get("fact_line"))}]
    out.extend(_indexed(spec, "candidates", "label", "line"))
    out.append({"key": "probe", "text": _s(spec.get("probe_label"))})
    return out


_ENUMERATORS = {
    schema.PLATE_TYPE_QUESTION_FORK: _question_fork,
    schema.PLATE_TYPE_MODEL_KNOBS: _model_knobs,
    schema.PLATE_TYPE_STRUCTURE_GROWTH: _structure_growth,
    schema.PLATE_TYPE_FIELD_MAP: _field_map,
    schema.PLATE_TYPE_MESH_SCALES: _mesh_scales,
    schema.PLATE_TYPE_FLUID_RESPONSE: _fluid_response,
    schema.PLATE_TYPE_CURVED_SPACE: _curved_space,
    schema.PLATE_TYPE_EXPANDING_GRID: _expanding_grid,
    schema.PLATE_TYPE_STRUCTURE_WEB: _structure_web,
    schema.PLATE_TYPE_SIGHTLINE_DISTORTION: _sightline_distortion,
    schema.PLATE_TYPE_POINT_TUPLES: _point_tuples,
    schema.PLATE_TYPE_NESTED_ZOOM: _nested_zoom,
    schema.PLATE_TYPE_SKY_SHELLS: _sky_shells,
    schema.PLATE_TYPE_CLUMP_ANATOMY: _clump_anatomy,
    schema.PLATE_TYPE_WORLDLINES: _worldlines,
    schema.PLATE_TYPE_PARTICLE_DECAY: _particle_decay,
    schema.PLATE_TYPE_COLLISION_EVENT: _collision_event,
    schema.PLATE_TYPE_APPARATUS: _apparatus,
    schema.PLATE_TYPE_LANDSCAPE_SURFACE: _landscape_surface,
    schema.PLATE_TYPE_PROJECTION_SHADOW: _projection_shadow,
    schema.PLATE_TYPE_SCENE: _scene,
    schema.PLATE_TYPE_PEAKS: _peaks,
    schema.PLATE_TYPE_PLANE_REGIONS: _plane_regions,
    schema.PLATE_TYPE_ELIMINATION: _elimination,
    schema.PLATE_TYPE_SCATTER_PAIR: _scatter_pair,
    schema.PLATE_TYPE_DIST_SHAPE: _dist_shape,
    schema.PLATE_TYPE_CURVE_WINDOW: _curve_window,
    schema.PLATE_TYPE_FRACTION_BARS: _fraction_bars,
    schema.PLATE_TYPE_INFLOW: _inflow,
    schema.PLATE_TYPE_RESCALED_RULER: _rescaled_ruler,
    schema.PLATE_TYPE_MIX_SEPARATE: _mix_separate,
    schema.PLATE_TYPE_SCALE_LAYERS: _scale_layers,
    schema.PLATE_TYPE_GLANCE: _glance,
    schema.PLATE_TYPE_CHAIN: _chain,
    schema.PLATE_TYPE_LANES: _lanes,
    schema.PLATE_TYPE_COMPARISON: _comparison,
    schema.PLATE_TYPE_RANGE: _range,
    schema.PLATE_TYPE_PREMISES: _premises,
}


#: 絵の型ごとの部品キーの形（``{i}`` は 0 から始まる番号）。:func:`enumerate_targets` の列挙規則と同じ並びで、
#: 一致はテストが見本の仕様の列挙と突き合わせて固定する。生成プロンプトの「札の target に入れてよいキー」の
#: 例示はここから作る（二重に書かない）。条件付きのキーは、その部品が描かれるときだけ使える。
PICTURE_KEY_SHAPES: dict[str, tuple[str, ...]] = {
    "scene": ("items/{i}",),
    "peaks": ("peaks/{i}", "areas", "reference"),
    "plane_regions": ("regions/{i}", "marker", "overlap"),
    "elimination": ("tokens/{i}", "steps/{i}", "result"),
    "scatter_pair": ("left", "right", "link"),
    "dist_shape": ("shapes/{i}", "reference"),
    "curve_window": ("curve", "features/{i}", "variant", "readout"),
    "fraction_bars": ("bars/{i}", "conditions/{i}"),
    "inflow": ("panels/{i}",),
    "rescaled_ruler": ("rulers/{i}", "link"),
    "mix_separate": ("sources/{i}", "mixed", "separator", "outputs/{i}"),
    "scale_layers": ("large", "small", "window", "effect"),
    "curved_space": ("surface", "bodies/{i}", "path", "flat"),
    "expanding_grid": ("stages/{i}", "objects", "wave"),
    "structure_web": ("nodes", "filaments", "voids", "observer", "box"),
    "sightline_distortion": ("observer", "real", "seen", "motion", "squashed", "stretched"),
    "point_tuples": ("points", "tuples/{i}", "sightline"),
    "nested_zoom": ("levels/{i}",),
    "sky_shells": ("observer", "shells/{i}", "depth", "wedge"),
    "clump_anatomy": ("clump", "core", "members", "surround", "motion"),
    "worldlines": ("background", "bodies/{i}", "exchange", "flat"),
    "mesh_scales": ("points", "coarse", "fine", "bars/{i}"),
    "fluid_response": ("panels/{i}", "medium"),
    "structure_growth": ("stages/{i}", "variants/{i}", "box"),
    "field_map": ("field", "probe", "value", "markers"),
    "question_fork": ("fact", "candidates/{i}", "probe"),
    "particle_decay": ("channels/{i}/parent", "channels/{i}/products/{i}", "channels/{i}/via", "compare"),
    "collision_event": ("center", "layers/{i}", "tracks/{i}", "displaced"),
    "apparatus": ("callouts/{i}", "caption"),
    "landscape_surface": ("surface", "ball", "height", "position"),
    "projection_shadow": ("region", "shadow", "true", "shift"),
    "model_knobs": ("machines/{i}", "machines/{i}/knobs/{i}", "input", "output", "compare"),
}


def key_shape(key: str) -> str:
    """部品キーの番号を ``{i}`` に置き換えた形（``channels/1/products/0`` → ``channels/{i}/products/{i}``）。"""
    return "/".join("{i}" if part.isdigit() else part for part in str(key or "").split("/"))


def overlay_targets(overlay: Any) -> list[dict]:
    """絵に重ねる札（v4）の部品 ``overlay/{i}``。kind が none・壊れた札は空。text は「札の見出し / ラベル」。"""
    if not schema.overlay_is_active(overlay):
        return []
    from core.label_vocab import PLATE_OVERLAY_TAG_LABELS

    out = []
    for i, item in enumerate(_list(overlay.get("items"))):
        item = _dict(item)
        out.append(
            {"key": f"overlay/{i}", "text": _join(PLATE_OVERLAY_TAG_LABELS.get(_s(item.get("tag")), ""), item.get("label"))}
        )
    return out


def enumerate_targets(plate_type: str, spec: Any, overlay: Any = None) -> list[dict]:
    """図の部品を ``[{"key": str, "text": str}]`` で返す（仕様の順・決定論）。未知の型・壊れた仕様は空。

    ``overlay``（v4 の札）を渡すと、絵の型の図に限り札の部品 ``overlay/{i}`` を後ろに足す。
    """
    fn = _ENUMERATORS.get(str(plate_type or ""))
    if fn is None or not isinstance(spec, dict):
        return []
    try:
        out = fn(spec)
    except Exception:  # noqa: BLE001 — 列挙できない図は「強調なし」で動画にする
        return []
    if overlay is not None and schema.is_picture_type(plate_type):
        try:
            out = out + overlay_targets(overlay)
        except Exception:  # noqa: BLE001
            pass
    return out


def target_keys(plate_type: str, spec: Any, overlay: Any = None) -> list[str]:
    return [t["key"] for t in enumerate_targets(plate_type, spec, overlay)]
