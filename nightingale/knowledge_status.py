"""The ``knowledge`` block of ``/api/health``, read by the hub's memory panel.

Two lanes:

* ``ontology`` (read): ratified business terms, joins and metrics taken from the central memory's ontology
  (:meth:`nightingale.ontology.OntologyHints.status`);
* ``publish``: datasets and figures sent to the central memory (``data_publish`` and the figure publication).
  ``published`` counts sends accepted since the app started, ``pending`` the writes waiting in the family outbox,
  ``refused`` the addresses whose last send was refused (a later accepted send of the same address clears it).

Counts, times and short reasons only: never a title, a term, a column or a value.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

_lock = threading.Lock()
_published = 0
_refused: dict[str, str] = {}
_last_error = ""
_last_ok: str | None = None
_last_error_at: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def record_publication(uri: str, result: dict) -> dict:
    """Note the outcome of one ``fam_know.remember`` and return it unchanged."""
    global _published, _last_error, _last_ok, _last_error_at
    with _lock:
        if result.get("ok") or result.get("queued"):
            if result.get("ok"):
                _published += 1
                _last_ok = _now()
            _refused.pop(uri, None)
            if not _refused:
                _last_error = ""
        else:
            reason = str(result.get("error") or result.get("kind") or "refused")[:300]
            _refused[uri] = reason
            _last_error, _last_error_at = reason, _now()
    return result


def publish_lane() -> dict[str, Any]:
    from .hoard_link import fam_know

    pending = fam_know._health().get("pending")
    with _lock:
        return {"publish": "push", "published": _published, "pending": pending, "refused": len(_refused),
                "last_error": _last_error, "last_ok": _last_ok, "last_error_at": _last_error_at}


def block(services: Any) -> dict[str, Any]:
    lanes: dict[str, Any] = {}
    ontology = getattr(services, "ontology", None)
    if ontology is not None:
        lanes["ontology"] = ontology.status()
    lanes["publish"] = publish_lane()
    return {"lanes": lanes}


def _reset_for_tests() -> None:
    global _published, _last_error, _last_ok, _last_error_at
    with _lock:
        _published, _last_error, _last_ok, _last_error_at = 0, "", None, None
        _refused.clear()
