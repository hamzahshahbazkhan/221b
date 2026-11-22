#!/usr/bin/env python3
"""Small command-line client for watsond."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def request(
    path: str,
    method: str = "GET",
    protected: bool = True,
    extra_headers: dict[str, str] | None = None,
    payload: dict | None = None,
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
    body = None
    if payload is not None:
        body = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"

    try:
        timeout = float(os.environ.get("WATSON_TIMEOUT_SECONDS", "120"))
    except ValueError:
        timeout = 120.0
    try:
        with urlopen(
            Request(
                f"{base_url}{path}",
                method=method,
                headers=headers,
                data=body,
            ),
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


def wait_for_job(job_id: str, timeout: float = 1800.0, interval: float = 5.0) -> dict:
    """Poll a job until it finishes, printing progress to stderr."""

    deadline = time.monotonic() + timeout
    last_status = ""
    while True:
        job = request(f"/jobs/{job_id}")
        status = str(job.get("status", ""))
        if status != last_status:
            detail = str(job.get("detail") or "")
            print(f"{status}: {detail}".rstrip(": "), file=sys.stderr)
            last_status = status
        if status in ("done", "failed"):
            return job
        if time.monotonic() >= deadline:
            raise SystemExit(f"timed out waiting for job {job_id}")
        time.sleep(interval)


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

    jobs = subparsers.add_parser("jobs")
    jobs.add_argument(
        "--limit",
        type=int,
        default=10,
        choices=range(1, 101),
        metavar="N",
        help="number of jobs to show (default: 10)",
    )
    jobs.add_argument("--status", choices=("queued", "running", "done", "failed"))

    job_cmd = subparsers.add_parser("job")
    job_cmd.add_argument("id")
    job_cmd.add_argument("--wait", action="store_true", help="poll until the job finishes")

    research = subparsers.add_parser("research")
    research.add_argument("prompt", nargs="+", help="the question to research")
    research.add_argument(
        "--level",
        choices=("shallow", "deep", "verydeep"),
        default="deep",
    )
    research.add_argument("--category", default="inbox")
    research.add_argument("--chat-id", type=int, default=0)
    research.add_argument("--wait", action="store_true", help="poll until the job finishes")

    args = parser.parse_args()
    if args.command == "health":
        result = request("/health", protected=False)
    elif args.command == "services":
        result = request("/services")
    elif args.command == "audit":
        result = request(f"/audit?limit={args.limit}")
    elif args.command == "disk":
        result = request("/system/disk")
    elif args.command == "jobs":
        query = f"/jobs?limit={args.limit}"
        if args.status:
            query += f"&status={args.status}"
        result = request(query)
    elif args.command == "job":
        result = wait_for_job(args.id) if args.wait else request(f"/jobs/{args.id}")
    elif args.command == "research":
        created = request(
            "/jobs",
            method="POST",
            payload={
                "role": "research",
                "kind": args.level,
                "category": args.category,
                "prompt": " ".join(args.prompt),
                "chat_id": args.chat_id,
            },
        )
        result = wait_for_job(created["id"]) if args.wait else created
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
