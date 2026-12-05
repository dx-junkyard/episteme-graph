"""作業台テスト用の in-memory store（実 DB 不使用）。

``core/workbench/store.py`` の公開関数と同じ名前・同じキーワード引数を持ち、持ち主・読める論文・
本人の置き方の保護・revision の規則を本物と同じ意味で守る。SQL の形そのもの（持ち主の絞り込みが
SQL の中にあること）は ``test_workbench_store.py`` が記録セッションで別に確かめる。
"""

from __future__ import annotations

import copy
import itertools
import uuid
from typing import Any, Iterable

from core.workbench import schema
from core.workbench import store as real_store

_counter = itertools.count(1)


def _new_id() -> str:
    return str(uuid.UUID(int=10_000 + next(_counter)))


def _now() -> str:
    return f"2026-11-21T00:00:{next(_counter) % 60:02d}"


class FakeSession:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0
        self.closed = 0

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed += 1

    def execute(self, *_a, **_k):  # pragma: no cover
        raise AssertionError("fake store を通さない SQL")


class FakeStore:
    WorkbenchStateError = real_store.WorkbenchStateError
    allowed_set = staticmethod(real_store.allowed_set)
    normalize_interface = staticmethod(real_store.normalize_interface)

    def __init__(self):
        self.frames: dict[str, dict] = {}
        self.nodes: dict[str, dict] = {}
        self.embeddings: dict[str, tuple[str, list[float]]] = {}
        self.placements: dict[tuple[str, str], dict] = {}
        self.fits: list[dict] = []
        self.parts: dict[str, dict] = {}
        self.instances: list[dict] = []
        self.challenges: dict[str, dict] = {}

    # --- 枠 ---
    def _own_frame(self, owner_id, frame_id):
        f = self.frames.get(str(frame_id))
        return f if f and f["owner_id"] == str(owner_id) else None

    def create_frame(self, session, *, owner_id, title, question="", scope_mode="all_visible",
                     scope_document_ids=None, origin="self", rival_of_frame_id=None):
        fid = _new_id()
        row = {
            "id": fid, "owner_id": str(owner_id), "title": title, "question": question,
            "scope_mode": scope_mode, "scope_document_ids": sorted(scope_document_ids or []),
            "status": "active", "revision": 1, "origin": origin,
            # 本物と同じく、本人の枠を指すときだけ刻む（他人の枠は NULL）。
            "rival_of_frame_id": rival_of_frame_id if self._own_frame(owner_id, rival_of_frame_id) else None,
            "created_at": _now(), "updated_at": _now(),
        }
        self.frames[fid] = row
        return copy.deepcopy(row)

    def list_frames(self, session, *, owner_id, include_archived=True):
        return [copy.deepcopy(f) for f in self.frames.values() if f["owner_id"] == str(owner_id)]

    def get_frame(self, session, *, owner_id, frame_id):
        f = self._own_frame(owner_id, frame_id)
        return copy.deepcopy(f) if f else None

    def update_frame(self, session, *, owner_id, frame_id, title=None, question=None, scope_mode=None,
                     scope_document_ids=None, status=None):
        f = self._own_frame(owner_id, frame_id)
        if not f:
            return None
        if title is not None:
            f["title"] = title
        if question is not None:
            f["question"] = question
        changed = False
        if scope_mode is not None and scope_mode != f["scope_mode"]:
            f["scope_mode"] = scope_mode
            changed = True
        if scope_document_ids is not None and sorted(scope_document_ids) != f["scope_document_ids"]:
            f["scope_document_ids"] = sorted(scope_document_ids)
            changed = True
        if status is not None:
            f["status"] = status
        if changed:
            f["revision"] += 1
        return copy.deepcopy(f)

    # --- ノード ---
    def list_nodes(self, session, *, owner_id, frame_id, include_retired=True):
        if not self._own_frame(owner_id, frame_id):
            return []
        out = [
            dict(n, has_embedding=n["id"] in self.embeddings)
            for n in self.nodes.values()
            if n["frame_id"] == str(frame_id) and (include_retired or n["status"] == "active")
        ]
        return sorted(out, key=lambda n: n["order_index"])

    def get_node(self, session, *, owner_id, frame_id, node_id):
        if not self._own_frame(owner_id, frame_id):
            return None
        n = self.nodes.get(str(node_id))
        return copy.deepcopy(n) if n and n["frame_id"] == str(frame_id) else None

    def create_node(self, session, *, owner_id, frame_id, kind, label, description="", parent_id=None,
                    order_index=None):
        f = self._own_frame(owner_id, frame_id)
        if not f:
            return None
        if kind not in schema.NODE_KINDS:
            raise real_store.WorkbenchStateError("bad kind")
        nid = _new_id()
        row = {
            "id": nid, "frame_id": f["id"], "kind": kind, "label": label, "description": description,
            "parent_id": parent_id, "order_index": order_index if order_index is not None else len(self.nodes),
            "status": "active", "embedding_source_hash": None, "created_at": _now(), "updated_at": _now(),
        }
        self.nodes[nid] = row
        f["revision"] += 1
        return copy.deepcopy(row)

    def update_node(self, session, *, owner_id, frame_id, node_id, **fields):
        f = self._own_frame(owner_id, frame_id)
        n = self.nodes.get(str(node_id))
        if not f or not n or n["frame_id"] != f["id"]:
            return None
        changed = False
        for key, value in fields.items():
            if value is None and key != "parent_id":
                continue
            if n.get(key) != value:
                n[key] = value
                changed = True
        if changed:
            f["revision"] += 1
        return copy.deepcopy(n)

    def load_node_embeddings(self, session, *, owner_id, frame_id):
        if not self._own_frame(owner_id, frame_id):
            return {}
        return {
            nid: (h, "[" + ",".join(str(x) for x in vec) + "]")
            for nid, (h, vec) in self.embeddings.items()
            if self.nodes[nid]["frame_id"] == str(frame_id) and self.nodes[nid]["status"] == "active"
        }

    def set_node_embeddings(self, session, *, owner_id, frame_id, embeddings):
        if not self._own_frame(owner_id, frame_id):
            return 0
        for nid, (vec, h) in embeddings.items():
            self.embeddings[nid] = (h, list(vec))
            self.nodes[nid]["embedding_source_hash"] = h
        return len(embeddings)

    # --- 置き方 ---
    def list_placements(self, session, *, owner_id, frame_id, allowed_document_ids):
        allowed = set(real_store.allowed_set(allowed_document_ids))
        if not self._own_frame(owner_id, frame_id) or not allowed:
            return []
        return [
            copy.deepcopy(p) for (fid, doc, _axis), p in self.placements.items()
            if fid == str(frame_id) and doc in allowed
        ]

    def _node_axis(self, frame_id):
        from core.workbench.fit import node_axis_keys

        return node_axis_keys([n for n in self.nodes.values() if n["frame_id"] == str(frame_id)])

    def set_self_placement(self, session, *, owner_id, frame_id, document_id, action, allowed_document_ids,
                           node_id=None, note=None, axis_id=None):
        f = self._own_frame(owner_id, frame_id)
        if not f or str(document_id) not in set(real_store.allowed_set(allowed_document_ids)):
            return None
        node_axis = self._node_axis(f["id"])
        doc_rows = {k[2]: v for k, v in self.placements.items() if k[0] == f["id"] and k[1] == str(document_id)}
        if action == "place":
            axis = node_axis.get(str(node_id or ""), schema.NO_AXIS_KEY)
        elif axis_id:
            axis = str(axis_id)
        elif len(doc_rows) == 1:
            axis = next(iter(doc_rows))
        elif len(set(node_axis.values())) == 1:
            axis = next(iter(set(node_axis.values())))
        else:
            axis = schema.NO_AXIS_KEY
        existing = doc_rows.get(axis)
        source, status, nearness, target = "self", "confirmed", None, None
        if action == "place":
            n = self.nodes.get(str(node_id or ""))
            if not n or n["frame_id"] != f["id"] or n["kind"] not in schema.PLACEABLE_NODE_KINDS:
                raise real_store.WorkbenchStateError("bad node")
            target = n["id"]
        elif action == "confirm":
            if not existing or not existing.get("node_id"):
                raise real_store.WorkbenchStateError("no auto placement")
            target, nearness = existing["node_id"], existing.get("nearness")
        elif action == "reject":
            status = "rejected"
        elif action == "release":
            source, status = "vector", "proposed"
        row = {
            "id": (existing or {}).get("id") or _new_id(), "frame_id": f["id"], "document_id": str(document_id),
            "axis_key": axis, "node_id": target, "source": source, "status": status, "nearness": nearness,
            "note": note if note is not None else (existing or {}).get("note", ""),
            "frame_revision": f["revision"], "created_at": _now(), "updated_at": _now(),
        }
        self.placements[(f["id"], str(document_id), axis)] = row
        return copy.deepcopy(row)

    def upsert_vector_placements(self, session, *, owner_id, frame_id, rows, allowed_document_ids, frame_revision):
        f = self._own_frame(owner_id, frame_id)
        allowed = set(real_store.allowed_set(allowed_document_ids))
        if not f:
            return 0
        written = 0
        for item in rows:
            doc = str(item["document_id"])
            if doc not in allowed:
                continue
            axis = str(item.get("axis_key") or schema.NO_AXIS_KEY)
            existing = self.placements.get((f["id"], doc, axis))
            if existing and existing["source"] == "self":
                continue
            self.placements[(f["id"], doc, axis)] = {
                "id": (existing or {}).get("id") or _new_id(), "frame_id": f["id"], "document_id": doc,
                "axis_key": axis,
                "node_id": item.get("node_id") if item.get("nearness") else None, "source": "vector",
                "status": "proposed", "nearness": item.get("nearness"), "note": "",
                "frame_revision": frame_revision, "created_at": _now(), "updated_at": _now(),
            }
            written += 1
        return written

    # --- 記録 ---
    def append_fit(self, session, *, owner_id, frame_id, frame_revision, placed_count, overflow_count, detail):
        if not self._own_frame(owner_id, frame_id):
            return None
        row = {
            "id": _new_id(), "frame_id": str(frame_id), "frame_revision": frame_revision,
            "computed_at": _now(), "placed_count": placed_count, "overflow_count": overflow_count,
            "detail": copy.deepcopy(dict(detail)),
        }
        self.fits.append(row)
        return copy.deepcopy(row)

    def list_fits(self, session, *, owner_id, frame_id, limit=2):
        if not self._own_frame(owner_id, frame_id):
            return []
        rows = [f for f in self.fits if f["frame_id"] == str(frame_id)]
        return [copy.deepcopy(r) for r in reversed(rows)][:limit]

    # --- 部品 ---
    def create_part(self, session, *, owner_id, layer, name, statement="", interface=None, status="draft",
                    attack_reading=None, allowed_document_ids=None):
        if layer not in schema.PART_LAYERS_ALL:
            raise real_store.WorkbenchStateError(f"invalid layer: {layer!r}")
        reading = {}
        if layer == schema.PART_LAYER_ATTACK_READING:
            reading = schema.normalize_attack_reading(attack_reading)
            if not reading["document_id"] or reading["document_id"] not in real_store.allowed_set(allowed_document_ids):
                raise real_store.WorkbenchStateError(schema.FACT_ATTACK_READING_DOCUMENT)
        pid = _new_id()
        row = {
            "id": pid, "owner_id": str(owner_id), "layer": layer, "name": name, "statement": statement,
            "attack_reading": reading,
            "interface": real_store.normalize_interface(interface), "status": status,
            "shared_entry_id": None, "shared_at": None, "created_at": _now(), "updated_at": _now(),
        }
        self.parts[pid] = row
        return copy.deepcopy(row)

    def list_parts(self, session, *, owner_id, include_retired=True):
        return [copy.deepcopy(p) for p in self.parts.values() if p["owner_id"] == str(owner_id)]

    def get_part(self, session, *, owner_id, part_id):
        p = self.parts.get(str(part_id))
        return copy.deepcopy(p) if p and p["owner_id"] == str(owner_id) else None

    def update_part(self, session, *, owner_id, part_id, **fields):
        p = self.parts.get(str(part_id))
        if not p or p["owner_id"] != str(owner_id):
            return None
        allowed = fields.pop("allowed_document_ids", None)
        reading = fields.pop("attack_reading", None)
        is_attack = p.get("layer") == schema.PART_LAYER_ATTACK_READING
        layer = fields.get("layer")
        if layer is not None and (layer == schema.PART_LAYER_ATTACK_READING) != is_attack:
            raise real_store.WorkbenchStateError(schema.FACT_ATTACK_READING_LAYER_FIXED)
        if is_attack and reading is not None:
            norm = schema.normalize_attack_reading(reading)
            if not norm["document_id"] or norm["document_id"] not in real_store.allowed_set(allowed):
                raise real_store.WorkbenchStateError(schema.FACT_ATTACK_READING_DOCUMENT)
            p["attack_reading"] = norm
        for key, value in fields.items():
            if value is not None:
                p[key] = real_store.normalize_interface(value) if key == "interface" else value
        return copy.deepcopy(p)

    def mark_part_shared(self, session, *, owner_id, part_id, entry_id):
        p = self.parts.get(str(part_id))
        if not p or p["owner_id"] != str(owner_id):
            return None
        p["shared_entry_id"], p["shared_at"] = entry_id, _now()
        return copy.deepcopy(p)

    def add_instance(self, session, *, owner_id, part_id, document_id, element_type, allowed_document_ids,
                     element_id="", symbol_map=None, quote="", note=""):
        p = self.parts.get(str(part_id))
        if not p or p["owner_id"] != str(owner_id):
            return None
        if str(document_id) not in set(real_store.allowed_set(allowed_document_ids)):
            return None
        row = {
            "id": _new_id(), "part_id": p["id"], "document_id": str(document_id), "element_type": element_type,
            "element_id": element_id, "symbol_map": dict(symbol_map or {}), "quote": quote, "note": note,
            "created_at": _now(),
        }
        self.instances.append(row)
        return copy.deepcopy(row)

    def list_instances(self, session, *, owner_id, part_id, allowed_document_ids):
        p = self.parts.get(str(part_id))
        allowed = set(real_store.allowed_set(allowed_document_ids))
        if not p or p["owner_id"] != str(owner_id):
            return []
        return [copy.deepcopy(i) for i in self.instances if i["part_id"] == p["id"] and i["document_id"] in allowed]

    # --- 指摘 ---
    def create_challenge(self, session, *, owner_id, frame_id, statement, evidence_quote, allowed_document_ids,
                         kind="counterexample", document_id=None):
        f = self._own_frame(owner_id, frame_id)
        if not f:
            return None
        if document_id and str(document_id) not in set(real_store.allowed_set(allowed_document_ids)):
            return None
        cid = _new_id()
        row = {
            "id": cid, "frame_id": f["id"], "kind": kind, "document_id": document_id, "statement": statement,
            "evidence_quote": evidence_quote, "status": "open", "response_note": "",
            "frame_revision": f["revision"], "created_at": _now(), "updated_at": _now(),
        }
        self.challenges[cid] = row
        return copy.deepcopy(row)

    def list_challenges(self, session, *, owner_id, frame_id, status=None):
        if not self._own_frame(owner_id, frame_id):
            return []
        return [copy.deepcopy(c) for c in self.challenges.values()
                if c["frame_id"] == str(frame_id) and (status is None or c["status"] == status)]

    def respond_challenge(self, session, *, owner_id, challenge_id, status, response_note):
        c = self.challenges.get(str(challenge_id))
        if not c or not self._own_frame(owner_id, c["frame_id"]):
            return None
        if status not in schema.CHALLENGE_RESPONSE_STATUSES:
            raise real_store.WorkbenchStateError("bad status")
        if not str(response_note or "").strip():
            raise real_store.WorkbenchStateError("note required")
        c["status"], c["response_note"] = status, response_note
        return copy.deepcopy(c)


def install(monkeypatch, fake: FakeStore, modules: Iterable[Any]) -> None:
    """``store`` 属性を持つモジュール群の store を fake に差し替える。"""
    for module in modules:
        monkeypatch.setattr(module, "store", fake)


def vec(*values: float) -> list[float]:
    return [float(v) for v in values]


def doc_id(n: int) -> str:
    return str(uuid.UUID(int=n))


__all__ = ["FakeSession", "FakeStore", "doc_id", "install", "vec"]
