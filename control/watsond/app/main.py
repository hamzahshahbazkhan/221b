"""Small, authenticated control plane for the 221B homelab."""

from datetime import datetime, timezone
import hmac
import os
import time

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import jobs as job_store
from .audit import recent, record
from .manifest import ManifestError, stack_entries
from .services import ComposeError, UnknownServiceError, change_service, list_services
from .system import disk_snapshot


VERSION = "0.2.1"
STARTED_AT = time.monotonic()
TOKENS = (
    ("cli", "WATSON_CLI_TOKEN"),
    ("telegram", "WATSON_TELEGRAM_TOKEN"),
    ("research", "WATSON_RESEARCH_TOKEN"),
    ("worker", "WATSON_WORKER_TOKEN"),
    ("metrics", "WATSON_METRICS_TOKEN"),
)
SERVICE_CONTROL_ROLES = ("cli", "telegram")
JOB_CLIENT_ROLES = ("cli", "research")
JOB_ROLES = ("research", "build")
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
    configured = [(actor, os.environ.get(variable, "")) for actor, variable in TOKENS]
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


def require_roles(*roles: str):
    """Accept a token whose client role is in ``roles``."""

    def dependency(actor: str = Depends(require_token)) -> str:
        if actor not in roles:
            try:
                record(
                    actor=actor,
                    action="authorization_denied",
                    service=None,
                    success=False,
                    detail=f"required role: {', '.join(roles)}",
                )
            except Exception:
                # The request must fail closed even if audit storage is down.
                pass
            raise HTTPException(
                status_code=403,
                detail=f"token role {actor} is not permitted for this endpoint",
            )
        return actor

    return dependency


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
def metrics(_: str = Depends(require_roles("metrics"))) -> Response:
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
def services(_: str = Depends(require_roles(*SERVICE_CONTROL_ROLES))) -> dict[str, object]:
    """Show status for the fixed set of homelab stacks."""

    try:
        return {"services": list_services()}
    except (ComposeError, UnknownServiceError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/services/{name}/{action}")
def service_action(
    name: str,
    action: str,
    actor: str = Depends(require_roles(*SERVICE_CONTROL_ROLES)),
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
def disk(_: str = Depends(require_roles(*SERVICE_CONTROL_ROLES))) -> dict[str, object]:
    """Report filesystem and Docker disk usage."""

    return disk_snapshot()


@app.post("/jobs")
def create_job(
    payload: dict = Body(...),
    actor: str = Depends(require_roles(*JOB_CLIENT_ROLES)),
) -> dict[str, object]:
    """Queue a research job and return its identifier."""

    role = str(payload.get("role", "research"))
    if role not in JOB_ROLES:
        raise HTTPException(status_code=400, detail=f"role must be one of: {', '.join(JOB_ROLES)}")
    if role != "research":
        raise HTTPException(status_code=403, detail="build jobs are not enabled yet")
    try:
        job = job_store.enqueue(
            role=role,
            kind=str(payload.get("kind", "")),
            category=str(payload.get("category", "inbox")),
            prompt=str(payload.get("prompt", "")),
            chat_id=int(payload.get("chat_id", 0) or 0),
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record(
        actor=actor,
        action="job_create",
        service=job["kind"],
        success=True,
        detail=f"{job['id']} {job['category']}",
    )
    return job


@app.get("/jobs")
def list_jobs(
    status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    actor: str = Depends(require_roles(*JOB_CLIENT_ROLES)),
) -> dict[str, object]:
    """List recent jobs, newest first."""

    try:
        role_filter = "research" if actor == "research" else None
        return {"jobs": job_store.list_jobs(limit=limit, status=status, role=role_filter)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/jobs/{job_id}")
def job_detail(
    job_id: str,
    actor: str = Depends(require_roles(*JOB_CLIENT_ROLES)),
) -> dict[str, object]:
    job = job_store.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    if actor == "research" and job["role"] != "research":
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    return job


@app.post("/jobs/{job_id}/claim")
def claim_job(
    job_id: str,
    role: str = Query(default="research"),
    _: str = Depends(require_roles("worker")),
) -> object:
    """Take the oldest queued job; ``job_id`` is advisory and may be ``next``."""

    del job_id  # the claim always takes the oldest queued job for this role
    if role != "research":
        raise HTTPException(status_code=403, detail="worker token may claim research jobs only")
    job = job_store.claim(role=role)
    if job is None:
        return Response(status_code=204)
    return job


@app.post("/jobs/stale/requeue")
def requeue_stale_jobs(
    _: str = Depends(require_roles("worker")),
) -> dict[str, int]:
    """Return abandoned ``running`` jobs to the queue."""

    return {"requeued": job_store.requeue_stale(role="research")}


@app.post("/jobs/{job_id}/progress")
def job_progress(
    job_id: str,
    payload: dict = Body(...),
    _: str = Depends(require_roles("worker")),
) -> dict[str, object]:
    existing = job_store.get(job_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    if existing["role"] != "research":
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    job = job_store.set_progress(job_id, str(payload.get("detail", "")))
    if job is None:
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    if job["status"] != "running":
        raise HTTPException(status_code=409, detail=f"job is {job['status']}, not running")
    return job


@app.post("/jobs/{job_id}/result")
def job_result(
    job_id: str,
    payload: dict = Body(...),
    _: str = Depends(require_roles("worker")),
) -> dict[str, object]:
    existing = job_store.get(job_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    if existing["role"] != "research":
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    try:
        job = job_store.finish(
            job_id,
            status=str(payload.get("status", "")),
            detail=str(payload.get("detail", "")),
            url=str(payload.get("url", "")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if job is None:
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    if job["status"] not in job_store.FINAL_STATUSES:
        raise HTTPException(status_code=409, detail=f"job is {job['status']}, not running")
    return job


@app.post("/jobs/{job_id}/ack")
def acknowledge_job(
    job_id: str,
    actor: str = Depends(require_roles(*JOB_CLIENT_ROLES)),
) -> dict[str, object]:
    """Mark a finished job as announced to its chat."""

    job = job_store.acknowledge(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    if actor == "research" and job["role"] != "research":
        raise HTTPException(status_code=404, detail=f"unknown job: {job_id}")
    return job


@app.get("/audit")
def audit(
    _: str = Depends(require_roles(*SERVICE_CONTROL_ROLES)),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, object]:
    return {"events": recent(limit)}
