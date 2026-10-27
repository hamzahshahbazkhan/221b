#!/usr/bin/env python3
"""Inspect and validate deploy/manifest.yaml."""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("WATSON_ROOT", str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT))

from control.watsond.app.manifest import (  # noqa: E402
    ROOT,
    ManifestError,
    load_manifest,
    stack_paths,
)


def _relative(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError as exc:
        raise ManifestError(f"path is outside the repository: {path}") from exc


def command_paths() -> int:
    for name, path in stack_paths().items():
        print(f"{_relative(path.parent)}")
    return 0


def command_names() -> int:
    for name in stack_paths():
        print(name)
    return 0


def command_validate() -> int:
    manifest = load_manifest()
    paths = stack_paths()
    for name, path in paths.items():
        relative = _relative(path)
        if not path.is_file():
            raise ManifestError(f"stack {name!r} points to missing file: {relative}")
        entry = manifest["stacks"][name]
        if not isinstance(entry.get("ports", []), list):
            raise ManifestError(f"stack {name!r} ports must be a list")
        health = entry.get("health", [])
        if health and not isinstance(health, list):
            raise ManifestError(f"stack {name!r} health must be a list")
    print(f"manifest: {len(paths)} stacks valid")
    return 0


def main(argv: list[str]) -> int:
    commands = {
        "paths": command_paths,
        "names": command_names,
        "validate": command_validate,
    }
    if len(argv) != 2 or argv[1] not in commands:
        print(f"usage: {argv[0]} {{{'|'.join(commands)}}}", file=sys.stderr)
        return 2
    try:
        return commands[argv[1]]()
    except ManifestError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
