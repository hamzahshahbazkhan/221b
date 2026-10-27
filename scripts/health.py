#!/usr/bin/env python3
"""Check the HTTP health endpoints declared in deploy/manifest.yaml."""

from __future__ import annotations

import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("WATSON_ROOT", str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT))

from control.watsond.app.manifest import ManifestError, load_manifest  # noqa: E402


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def expand(value: str) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in os.environ:
            raise ManifestError(f"health check references unset variable: {key}")
        return os.environ[key]

    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", replace, value)


def check_url(url: str) -> tuple[bool, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "221B-health/1"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            code = response.status
    except urllib.error.HTTPError as exc:
        code = exc.code
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, f"unreachable ({type(exc).__name__})"
    if 200 <= code < 400:
        return True, str(code)
    return False, f"HTTP {code}"


def main() -> int:
    load_env(REPO_ROOT / ".env")
    try:
        manifest = load_manifest()
    except ManifestError as exc:
        print(f"FAIL manifest: {exc}", file=sys.stderr)
        return 1

    failures = 0
    checks = 0
    for name, entry in manifest["stacks"].items():
        health = entry.get("health", [])
        if isinstance(health, str):
            health = [health]
        if not health:
            print(f"SKIP {name}: no health endpoint")
            continue
        for raw in health:
            checks += 1
            try:
                url = expand(raw)
                ok, detail = check_url(url)
            except ManifestError as exc:
                ok, detail = False, str(exc)
            if ok:
                print(f"PASS {name}: {detail}")
            else:
                failures += 1
                print(f"FAIL {name}: {detail}", file=sys.stderr)

    print(f"health: {checks - failures}/{checks} checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
