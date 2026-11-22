"""Read-only host facts exposed by watsond.

Kept separate from ``services`` so the router in ``main`` does not grow
process handling, and so the Docker call can be cached without leaking
state into the Compose helpers.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CACHE_SECONDS = 60.0
DOCKER_TIMEOUT_SECONDS = 8

_DOCKER_GROUPS = {
    "Images": "images",
    "Containers": "containers",
    "Local Volumes": "volumes",
    "Build Cache": "build_cache",
}

_cache: tuple[float, dict[str, Any]] | None = None
_cache_lock = threading.Lock()


def data_root() -> Path:
    """Return the runtime data root without binding it at import time."""

    return Path(os.environ.get("DATA_ROOT", "/srv/221B-data"))


def _device(path: Path) -> int:
    """Return the filesystem id for a path."""

    return os.stat(path).st_dev


def _filesystems() -> list[dict[str, Any]]:
    """Report ``/`` and the data root, skipping a duplicate device."""

    seen: set[int] = set()
    entries: list[dict[str, Any]] = []
    for path in (Path("/"), data_root()):
        label = str(path)
        try:
            # A bind mount can put DATA_ROOT on the same device as /.
            device = _device(path)
            if device in seen:
                continue
            seen.add(device)
            usage = shutil.disk_usage(path)
        except OSError as exc:
            entries.append({"path": label, "error": str(exc)})
            continue
        entries.append(
            {
                "path": label,
                "total_bytes": usage.total,
                "used_bytes": usage.used,
                "free_bytes": usage.free,
                "used_percent": round(usage.used / usage.total * 100, 1)
                if usage.total
                else 0.0,
            }
        )
    return entries


def _as_int(value: Any) -> Any:
    """Coerce Docker's stringified counts, leaving odd values untouched."""

    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def _docker() -> dict[str, Any]:
    """Summarize Docker usage, degrading to an error instead of raising."""

    try:
        completed = subprocess.run(
            ["docker", "system", "df", "--format", "{{json .}}"],
            capture_output=True,
            text=True,
            timeout=DOCKER_TIMEOUT_SECONDS,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": False, "error": str(exc)}

    groups: dict[str, Any] = {"available": True}
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        name = _DOCKER_GROUPS.get(str(row.get("Type", "")))
        if not name:
            continue
        groups[name] = {
            "count": _as_int(row.get("TotalCount", 0)),
            "active": _as_int(row.get("Active", 0)),
            "size": row.get("Size", ""),
            "reclaimable": row.get("Reclaimable", ""),
        }
    return groups


def disk_snapshot(force: bool = False) -> dict[str, Any]:
    """Return filesystem and Docker usage, cached for a short interval."""

    global _cache

    with _cache_lock:
        now = time.monotonic()
        if not force and _cache is not None and now - _cache[0] < CACHE_SECONDS:
            return _cache[1]
        snapshot = {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "filesystems": _filesystems(),
            "docker": _docker(),
        }
        _cache = (now, snapshot)
        return snapshot


def reset_cache() -> None:
    """Drop the cached snapshot; used by tests and after maintenance."""

    global _cache
    with _cache_lock:
        _cache = None
