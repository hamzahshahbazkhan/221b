"""Allowlisted Docker Compose operations for the homelab."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any


ROOT = Path(os.environ.get("WATSON_ROOT", "/srv/221B"))

# These names are the only stacks watsond is allowed to touch.
STACKS: dict[str, Path] = {
    "nextcloud": ROOT / "core/nextcloud/docker-compose.yml",
    "immich": ROOT / "core/immich/docker-compose.yml",
    "memos": ROOT / "core/memos/docker-compose.yml",
    "kavita": ROOT / "modules/kavita/docker-compose.yml",
    "local_ai": ROOT / "modules/local_ai/docker-compose.yml",
}
STACK_LOCKS = {name: threading.Lock() for name in STACKS}


class UnknownServiceError(ValueError):
    """Raised when a caller requests a stack outside the allowlist."""


class ComposeError(RuntimeError):
    """Raised when a fixed Compose command fails."""


def _compose_args(name: str, *args: str) -> list[str]:
    try:
        compose_file = STACKS[name]
    except KeyError as exc:
        raise UnknownServiceError(name) from exc

    if not compose_file.is_file():
        raise ComposeError(f"Compose file does not exist: {compose_file}")
    env_file = ROOT / ".env"
    if not env_file.is_file():
        raise ComposeError(f"environment file does not exist: {env_file}")

    return [
        "docker",
        "compose",
        "--env-file",
        str(env_file),
        "-f",
        str(compose_file),
        *args,
    ]


def _run(name: str, *args: str) -> str:
    try:
        completed = subprocess.run(
            _compose_args(name, *args),
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ComposeError("docker executable is not available") from exc
    except subprocess.TimeoutExpired as exc:
        raise ComposeError("docker compose operation timed out after 60 seconds") from exc
    if completed.returncode:
        message = completed.stderr.strip() or completed.stdout.strip()
        raise ComposeError(message or f"docker compose exited with {completed.returncode}")
    return completed.stdout.strip()


def list_services() -> dict[str, list[dict[str, Any]]]:
    """Return Compose's status for every allowlisted stack."""

    result: dict[str, list[dict[str, Any]]] = {}
    for name in STACKS:
        result[name] = _status_rows(name)
    return result


def _status_rows(name: str) -> list[dict[str, Any]]:
    output = _run(name, "ps", "-a", "--format", "json")
    if not output:
        return []
    try:
        parsed = json.loads(output)
        rows = parsed if isinstance(parsed, list) else [parsed]
    except json.JSONDecodeError:
        if not output:
            return []
        try:
            rows = [json.loads(line) for line in output.splitlines()]
        except json.JSONDecodeError as exc:
            raise ComposeError(f"invalid status output for {name}") from exc
    return [
        {
            "name": row.get("Name", ""),
            "service": row.get("Service", ""),
            "state": row.get("State", ""),
            "status": row.get("Status", ""),
            "health": row.get("Health", ""),
        }
        for row in rows
        if isinstance(row, dict)
    ]


def _wait_for_state(name: str, desired: str, timeout: int = 45) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rows = _status_rows(name)
        if rows:
            if desired == "running":
                ready = all(
                    row["state"] == "running"
                    and row["health"] in ("", "healthy")
                    for row in rows
                )
            else:
                ready = all(row["state"] in ("exited", "created") for row in rows)
            if ready:
                return
        time.sleep(1)
    raise ComposeError(f"{name} did not reach {desired} state within {timeout} seconds")


def change_service(name: str, action: str) -> str:
    """Run one fixed lifecycle action on one allowlisted stack."""

    if name not in STACKS:
        raise UnknownServiceError(name)
    if action not in {"start", "stop", "restart"}:
        raise ValueError(f"unsupported action: {action}")
    lock = STACK_LOCKS[name]
    if not lock.acquire(blocking=False):
        raise ComposeError(f"an operation is already in progress for {name}")
    try:
        if action == "start":
            _run(name, "up", "-d")
            desired = "running"
        elif action == "stop":
            _run(name, "stop")
            desired = "stopped"
        else:
            _run(name, "restart")
            desired = "running"
        _wait_for_state(name, desired)
        return desired
    finally:
        lock.release()
