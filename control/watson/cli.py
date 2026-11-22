#!/usr/bin/env python3
"""Small command-line client for watsond."""

from __future__ import annotations

import argparse
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def request(
    path: str,
    method: str = "GET",
    protected: bool = True,
    extra_headers: dict[str, str] | None = None,
) -> dict:
    base_url = os.environ.get("WATSOND_URL", "http://127.0.0.1:8765").rstrip("/")
    headers = {"Accept": "application/json"}
    if protected:
        token = os.environ.get("WATSON_CLI_TOKEN", "")
        if not token:
            raise SystemExit("WATSON_CLI_TOKEN is not set")
        headers["Authorization"] = f"Bearer {token}"
    if extra_headers:
        headers.update(extra_headers)

    try:
        timeout = float(os.environ.get("WATSON_TIMEOUT_SECONDS", "120"))
    except ValueError:
        timeout = 120.0
    try:
        with urlopen(
            Request(f"{base_url}{path}", method=method, headers=headers),
            timeout=max(5.0, timeout),
        ) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            detail = json.load(exc)["detail"]
        except (ValueError, KeyError):
            detail = exc.reason
        raise SystemExit(f"watsond returned HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise SystemExit(f"cannot reach watsond: {exc.reason}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(prog="watson", description="Control the homelab through watsond")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("health")
    subparsers.add_parser("services")
    subparsers.add_parser("disk")
    audit = subparsers.add_parser("audit")
    audit.add_argument(
        "--limit",
        type=int,
        default=10,
        choices=range(1, 201),
        metavar="N",
        help="number of newest audit events to show (default: 10)",
    )

    action = subparsers.add_parser("service")
    action.add_argument("action", choices=("start", "stop", "restart"))
    action.add_argument(
        "name",
        metavar="NAME",
        help="stack name; run 'watson services' to list them",
    )
    action.add_argument(
        "--confirm",
        action="store_true",
        help="required when stopping a service",
    )

    args = parser.parse_args()
    if args.command == "health":
        result = request("/health", protected=False)
    elif args.command == "services":
        result = request("/services")
    elif args.command == "audit":
        result = request(f"/audit?limit={args.limit}")
    elif args.command == "disk":
        result = request("/system/disk")
    else:
        if args.action == "stop" and not args.confirm:
            raise SystemExit(
                f"stopping {args.name} requires --confirm; "
                "this is intentionally destructive"
            )
        headers = (
            {"X-Watson-Confirm": f"stop {args.name}"}
            if args.action == "stop"
            else None
        )
        result = request(
            f"/services/{args.name}/{args.action}",
            method="POST",
            extra_headers=headers,
        )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
