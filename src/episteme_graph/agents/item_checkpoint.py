"""Stage-internal checkpoint for agents that make one LLM call per item (IK-1467).

``claim_qualification`` (per span) and ``equation_semantics`` (per equation) hand the
validated result of every item to a callback, and accept the same state back so an
interrupted run does not re-ask what it already answered. The caller (orchestrator)
stores the state opaquely; this module owns the format and never touches a DB.

* The key of an entry is the content hash of **everything the item's result depends
  on** (the messages actually sent, the structured input, the image). A changed prompt
  or body text therefore misses and the item is asked again.
* An item ID that is regenerated on every run (``run_local_id``) is replaced by a
  placeholder in the key and the stored result, and put back as the current one.
* Only validated answers are recorded. Fallback records (LLM error / repair exhausted)
  are the caller's responsibility to leave out, so they are asked again.
* Fail-soft: an unreadable state, an unhashable input or a failing callback only means
  "no checkpoint" — the item goes to the LLM as before.

``rhetorical_role`` keeps its own format (``window.py``): its unit is a window of blocks.
"""
from __future__ import annotations

import hashlib
import json
import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)

#: Bump when the stored record or its post-processing changes meaning while the
#: prompt stays the same — older states are then ignored.
ITEM_CHECKPOINT_VERSION = 1


_RUN_LOCAL_ID = "__run_local_id__"


def _swap(text: str, old: str | None, new: str | None) -> str:
    return text.replace(old, new) if old and new else text


def item_fingerprint(*parts: Any, run_local_id: str | None = None) -> str | None:
    """Content hash of JSON-able ``parts``; ``None`` when they cannot be serialized."""
    try:
        material = json.dumps(
            [ITEM_CHECKPOINT_VERSION, *parts], ensure_ascii=False, sort_keys=True
        )
        material = _swap(material, run_local_id, _RUN_LOCAL_ID)
        return hashlib.sha256(material.encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        logger.warning("item checkpoint: input is not serializable; not reusable", exc_info=True)
        return None


class ItemCheckpoint:
    """Validated per-item results of one stage, keyed by input fingerprint."""

    def __init__(self, state: Any = None, callback: Callable[[dict], None] | None = None) -> None:
        self._callback = callback
        self._items: dict[str, dict] = {}
        #: Items answered from the previous state (no LLM call) in this run.
        self.reused = 0
        if isinstance(state, dict) and state.get("version") == ITEM_CHECKPOINT_VERSION:
            items = state.get("items")
            if isinstance(items, dict):
                self._items = {k: v for k, v in items.items() if isinstance(v, dict)}

    def restore(
        self,
        fingerprint: str | None,
        load: Callable[[dict], Any],
        run_local_id: str | None = None,
    ) -> Any | None:
        """The stored result rebuilt by ``load``, or ``None`` (= ask the LLM).

        ``load`` returns ``None`` when the rebuilt result no longer validates.
        """
        stored = self._items.get(fingerprint) if fingerprint else None
        if stored is None:
            return None
        try:
            # Copy: later stages mutate records in place; the state must stay as saved.
            result = load(json.loads(_swap(json.dumps(stored), _RUN_LOCAL_ID, run_local_id)))
        except Exception:
            logger.warning("item checkpoint: stored result is unreadable; asking again", exc_info=True)
            return None
        if result is not None:
            self.reused += 1
        return result

    def record(
        self, fingerprint: str | None, result: dict, run_local_id: str | None = None
    ) -> None:
        if self._callback is None or not fingerprint:
            return
        try:
            self._items[fingerprint] = json.loads(
                _swap(json.dumps(result, ensure_ascii=False), run_local_id, _RUN_LOCAL_ID)
            )
            self._callback({"version": ITEM_CHECKPOINT_VERSION, "items": dict(self._items)})
        except Exception:
            logger.warning("item checkpoint: failed to save (non-fatal)", exc_info=True)
