#!/usr/bin/env python3
"""Render least-privilege systemd EnvironmentFiles from the private .env."""

from __future__ import annotations

import argparse
import os
import re
import stat
import sys
import tempfile
from pathlib import Path


SERVICE_KEYS = {
    "watsonbot": {
        "WATSOND_URL",
        "WATSON_TIMEOUT_SECONDS",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_ALLOWED_USER_IDS",
        "WATSON_TELEGRAM_TOKEN",
    },
    "researchbot": {
        "WATSOND_URL",
        "TELEGRAM_RESEARCH_BOT_TOKEN",
        "TELEGRAM_ALLOWED_USER_IDS",
        "WATSON_RESEARCH_TOKEN",
    },
    "alertsbot": {
        "TELEGRAM_ALERTS_BOT_TOKEN",
        "TELEGRAM_ALLOWED_USER_IDS",
        "GRAFANA_URL",
        "GRAFANA_API_TOKEN",
    },
    "research-worker": {
        "DATA_ROOT",
        "WATSOND_URL",
        "WATSON_WORKER_TOKEN",
        "RESEARCH_REPO",
        "RESEARCH_MODEL",
        "RESEARCH_TIMEOUT_SECONDS",
        "RESEARCH_SITE_URL",
    },
}

REQUIRED_KEYS = {
    "watsonbot": {
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_ALLOWED_USER_IDS",
        "WATSON_TELEGRAM_TOKEN",
    },
    "researchbot": {
        "TELEGRAM_RESEARCH_BOT_TOKEN",
        "TELEGRAM_ALLOWED_USER_IDS",
        "WATSON_RESEARCH_TOKEN",
    },
    "alertsbot": {
        "TELEGRAM_ALERTS_BOT_TOKEN",
        "TELEGRAM_ALLOWED_USER_IDS",
        "GRAFANA_URL",
        "GRAFANA_API_TOKEN",
    },
    "research-worker": {"WATSON_WORKER_TOKEN", "RESEARCH_MODEL"},
}
ASSIGNMENT = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def parse_env(source: Path) -> dict[str, str]:
    """Read simple dotenv assignments without evaluating shell syntax."""

    values: dict[str, str] = {}
    for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = ASSIGNMENT.fullmatch(line)
        if not match:
            raise ValueError(f"unsupported .env syntax on line {number}")
        key, value = match.groups()
        if key in values:
            raise ValueError(f"duplicate .env key on line {number}: {key}")
        values[key] = value
    return values


def render(
    source: Path,
    destination: Path,
    research_repo: str = "/srv/221B-data/research/repo",
) -> list[Path]:
    """Write one mode-600 environment file per bot/worker, without printing values."""

    source_info = source.lstat()
    if not stat.S_ISREG(source_info.st_mode):
        raise ValueError("source .env must be a regular file, not a symlink")
    if stat.S_IMODE(source_info.st_mode) & 0o077:
        raise ValueError("source .env must not be readable by group or other users")
    values = parse_env(source)
    for service, required in REQUIRED_KEYS.items():
        missing = sorted(required - values.keys())
        empty = sorted(key for key in required & values.keys() if not values[key].strip())
        if missing or empty:
            keys = ", ".join(missing + empty)
            raise ValueError(f"{service}: required .env settings missing or empty: {keys}")
    # The isolated worker gets its own clone in runtime data, not the operator's
    # interactive checkout. The .env value is retained for manual invocations.
    values["RESEARCH_REPO"] = research_repo

    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination_info = destination.lstat()
    if not stat.S_ISDIR(destination_info.st_mode):
        raise ValueError("destination must be a real directory, not a symlink")
    if os.geteuid() == 0 and destination_info.st_uid != 0:
        raise ValueError("destination directory must be root-owned")
    os.chmod(destination, 0o700)
    outputs = []
    for service, keys in SERVICE_KEYS.items():
        selected = keys & values.keys()
        content = "".join(f"{key}={values[key]}\n" for key in sorted(selected))
        fd, temporary = tempfile.mkstemp(prefix=f".{service}.", dir=destination)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, 0o600)
            target = destination / f"{service}.env"
            os.replace(temporary, target)
            outputs.append(target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, default=Path(__file__).resolve().parents[1] / ".env"
    )
    parser.add_argument("--destination", type=Path, default=Path("/etc/221b"))
    parser.add_argument("--research-repo", default="/srv/221B-data/research/repo")
    args = parser.parse_args()
    try:
        files = render(args.source, args.destination, args.research_repo)
    except (OSError, ValueError) as exc:
        print(f"service environment generation failed: {exc}", file=sys.stderr)
        return 1
    for path in files:
        print(f"wrote {path} (mode 600; values not displayed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
