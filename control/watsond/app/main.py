"""Small, authenticated control plane for the 221B homelab."""

from datetime import datetime, timezone
import hmac
import os
import time

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .audit import recent, record
from .manifest import ManifestError, stack_entries
from .services import ComposeError, UnknownServiceError, change_service, list_services
from .system import disk_snapshot


VERSION = "0.2.0"
STARTED_AT = time.monotonic()
app = FastAPI(
    title="watsond",
    version=VERSION,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
bearer = HTTPBearer(auto_error=False)


def require_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> str:
    """Require a configured client token and return its audit identity."""

    supplied = credentials.credentials if credentials else ""
    configured = [
        ("cli", os.environ.get("WATSON_CLI_TOKEN", "")),
        ("telegram", os.environ.get("WATSON_TELEGRAM_TOKEN", "")),
    ]
    for actor, expected in configured:
        if expected and hmac.compare_digest(supplied, expected):
            return actor

    try:
        record(
            actor="unauthenticated",
            action="auth_failed",
            service=None,
            success=False,
            detail="invalid bearer token",
        )
    except Exception:
        # Authentication must still fail closed if the audit database is unavailable.
        pass
    raise HTTPException(status_code=401, detail="valid bearer token required")


@app.get("/health")
def health() -> dict[str, object]:
    """Return a small liveness response for monitoring and later bot use."""

    return {
        "status": "ok",
        "service": "watsond",
        "version": VERSION,
        "uptime_seconds": int(time.monotonic() - STARTED_AT),
        "time": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/version")
def version() -> dict[str, object]:
    """Return stable build and manifest metadata without exposing secrets."""

    try:
        stack_count = len(stack_entries())
    except ManifestError:
        stack_count = 0
    return {
        "service": "watsond",
        "version": VERSION,
        "manifest_stacks": stack_count,
    }


@app.get("/metrics")
def metrics(_: str = Depends(require_token)) -> Response:
    """Expose a small Prometheus-compatible metric set."""

    try:
        stack_count = len(stack_entries())
    except ManifestError:
        stack_count = 0
    lines = [
        "# HELP watsond_up Whether watsond is running.",
        "# TYPE watsond_up gauge",
        "watsond_up 1",
        "# HELP watsond_uptime_seconds Seconds since watsond started.",
        "# TYPE watsond_uptime_seconds gauge",
        f"watsond_uptime_seconds {int(time.monotonic() - STARTED_AT)}",
        "# HELP watsond_manifest_stacks Number of stacks in the deploy manifest.",
        "# TYPE watsond_manifest_stacks gauge",
        f"watsond_manifest_stacks {stack_count}",
        "# HELP watsond_info Build information.",
        "# TYPE watsond_info gauge",
        f'watsond_info{{version="{VERSION}"}} 1',
    ]
    return Response(
        "\n".join(lines) + "\n",
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@app.get("/services")
def services(_: str = Depends(require_token)) -> dict[str, object]:
    """Show status for the fixed set of homelab stacks."""

    try:
        return {"services": list_services()}
    except (ComposeError, UnknownServiceError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/services/{name}/{action}")
def service_action(
    name: str,
    action: str,
    actor: str = Depends(require_token),
    x_watson_confirm: str | None = Header(default=None),
) -> dict[str, str]:
    """Start, stop, or restart one allowlisted stack."""

    if action == "stop" and x_watson_confirm != f"stop {name}":
        record(
            actor=actor,
            action=action,
            service=name,
            success=False,
            detail="confirmation required",
        )
        raise HTTPException(
            status_code=409,
            detail=f"stopping requires header X-Watson-Confirm: stop {name}",
        )
    try:
        state = change_service(name, action)
        record(actor=actor, action=action, service=name, success=True, detail=f"verified:{state}")
    except UnknownServiceError as exc:
        record(actor=actor, action=action, service=name, success=False, detail=str(exc))
        raise HTTPException(status_code=404, detail=f"unknown service: {name}") from exc
    except ValueError as exc:
        record(actor=actor, action=action, service=name, success=False, detail=str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ComposeError as exc:
        record(actor=actor, action=action, service=name, success=False, detail=str(exc))
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"service": name, "action": action, "status": "completed", "state": state}


@app.get("/system/disk")
def disk(_: str = Depends(require_token)) -> dict[str, object]:
    """Report filesystem and Docker disk usage."""

    return disk_snapshot()


@app.get("/audit")
def audit(
    _: str = Depends(require_token),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, object]:
    return {"events": recent(limit)}
