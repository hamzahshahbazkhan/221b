"""Load and validate the single source of truth for 221B stacks."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


ROOT = Path(
    os.environ.get("WATSON_ROOT", str(Path(__file__).resolve().parents[3]))
).resolve()
MANIFEST_PATH = Path(
    os.environ.get("WATSON_MANIFEST", str(ROOT / "deploy" / "manifest.yaml"))
)


class ManifestError(RuntimeError):
    """Raised when the deploy manifest is missing or invalid."""


def load_manifest(path: Path | None = None) -> dict[str, Any]:
    """Read the manifest and validate its top-level shape."""

    target = path or MANIFEST_PATH
    if not target.is_file():
        raise ManifestError(f"manifest does not exist: {target}")
    try:
        raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ManifestError(f"manifest is not valid YAML: {target}") from exc
    if not isinstance(raw, dict):
        raise ManifestError("manifest root must be a mapping")
    stacks = raw.get("stacks")
    if not isinstance(stacks, dict) or not stacks:
        raise ManifestError("manifest must define at least one stack")

    for name, entry in stacks.items():
        if not isinstance(name, str) or not name:
            raise ManifestError("stack names must be non-empty strings")
        if not isinstance(entry, dict):
            raise ManifestError(f"stack {name!r} must be a mapping")
        raw_path = entry.get("path")
        if not isinstance(raw_path, str) or not raw_path:
            raise ManifestError(f"stack {name!r} is missing a path")
        candidate = Path(raw_path)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise ManifestError(
                f"stack {name!r} path must be relative and stay inside the repository"
            )
        resolved = (ROOT / candidate).resolve()
        if resolved != ROOT and ROOT not in resolved.parents:
            raise ManifestError(f"stack {name!r} path escapes the repository")
        if entry.get("kind", "compose") != "compose":
            raise ManifestError(f"stack {name!r} has unsupported kind")

    return raw


def validate_manifest(path: Path | None = None) -> dict[str, Any]:
    """Validate the manifest and the Compose files it references."""

    manifest = load_manifest(path)
    for name, entry in manifest["stacks"].items():
        compose_file = (ROOT / entry["path"]).resolve()
        if not compose_file.is_file():
            relative = compose_file.relative_to(ROOT)
            raise ManifestError(f"stack {name!r} points to missing file: {relative}")
        if not isinstance(entry.get("ports", []), list):
            raise ManifestError(f"stack {name!r} ports must be a list")
        health = entry.get("health", [])
        if health and not isinstance(health, list):
            raise ManifestError(f"stack {name!r} health must be a list")
    return manifest


def stack_entries(path: Path | None = None) -> dict[str, dict[str, Any]]:
    """Return the validated stack mapping."""

    manifest = load_manifest(path)
    return manifest["stacks"]


def stack_paths(path: Path | None = None) -> dict[str, Path]:
    """Return stack name to resolved Compose file path."""

    return {
        name: (ROOT / entry["path"]).resolve()
        for name, entry in stack_entries(path).items()
    }
