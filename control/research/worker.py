"""Research worker: claim a job, run the agent, validate, publish.

The worker is deliberately the only component that touches Git. The agent can
only write inside ``content/``; everything else — index pages, commits, pushes —
happens here, after validation.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import render, validate


WATSOND_URL = os.environ.get("WATSOND_URL", "http://127.0.0.1:8765").rstrip("/")
TOKEN = os.environ.get("WATSON_WORKER_TOKEN", "")
BASE_REPO = Path(
    os.environ.get("RESEARCH_REPO", str(Path.home() / "Projects" / "research"))
).expanduser()
REPO = BASE_REPO
DATA_ROOT = Path(os.environ.get("DATA_ROOT", "/srv/221B-data"))
WORKTREE_ROOT = Path(
    os.environ.get("RESEARCH_WORKTREE_ROOT", str(DATA_ROOT / "research" / "worktrees"))
).expanduser()
MODEL = os.environ.get("RESEARCH_MODEL", "opencode-go/deepseek-v4.1-flash")
TIMEOUT = int(os.environ.get("RESEARCH_TIMEOUT_SECONDS", "1200"))
LEVEL_TIMEOUTS = {"shallow": 420, "deep": 900, "verydeep": 1800}
SITE_URL = os.environ.get("RESEARCH_SITE_URL", "").rstrip("/")
POLL_SECONDS = float(os.environ.get("RESEARCH_POLL_SECONDS", "5"))

WORD_TARGETS = {
    "shallow": "400-700 words, 2-3 sections, at most 4 sources",
    "deep": "1200-1800 words, 4-6 sections, 5-8 sources",
    "verydeep": "2500-3500 words, 6-9 sections, 8-12 sources",
}


def log(message: str) -> None:
    print(f"[research] {message}", flush=True)


def acquire_worker_lock(path: Path | None = None):
    """Prevent a manual worker and its systemd instance from racing."""

    lock_path = path or (DATA_ROOT / "research" / "worker.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def agent_environment(repo: Path) -> dict[str, str]:
    """Pass OpenCode only runtime paths, never Watson or deployment credentials."""

    allowed = {
        "HOME",
        "PATH",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TERM",
        "NO_COLOR",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "TAVILY_API_KEY",
    }
    environment = {key: os.environ[key] for key in allowed if os.environ.get(key)}
    environment["PATH"] = environment.get("PATH", "/usr/bin:/bin")
    environment["PWD"] = str(repo)
    return environment


def api(path: str, method: str = "GET", payload: dict | None = None) -> dict | None:
    if not TOKEN:
        raise RuntimeError("WATSON_WORKER_TOKEN is not set")
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Accept": "application/json", "Authorization": f"Bearer {TOKEN}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(f"{WATSOND_URL}{path}", method=method, headers=headers, data=body)
    try:
        with urlopen(request, timeout=30) as response:
            raw = response.read()
    except HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        raise RuntimeError(f"watsond HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"watsond unavailable: {exc.reason}") from exc
    return json.loads(raw) if raw else None


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=180,
        check=check,
    )


def git_at(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=180,
        check=check,
    )


def has_remote(repo: Path | None = None) -> bool:
    return git_at(repo or REPO, "remote", "get-url", "origin", check=False).returncode == 0


def workspace_is_clean(repo: Path | None = None) -> bool:
    return not git_at(repo or REPO, "status", "--porcelain", "-uall").stdout.strip()


def prepare(job_id: str) -> list[str]:
    """Refresh the base checkout and create an isolated worktree for a job."""

    global REPO
    REPO = BASE_REPO
    if not re.fullmatch(r"[a-f0-9]{8}", job_id):
        return ["invalid job id"]
    if not (BASE_REPO / ".git").exists():
        return [f"research repo not found at {BASE_REPO}"]
    if not workspace_is_clean(BASE_REPO):
        return ["workspace has uncommitted changes; refusing to run"]
    if not has_remote(BASE_REPO):
        return ["research repo has no origin remote; refusing to publish locally only"]
    pulled = git_at(BASE_REPO, "pull", "--ff-only", check=False)
    if pulled.returncode != 0:
        return [f"git pull failed: {pulled.stderr.strip()[:200]}"]

    WORKTREE_ROOT.mkdir(parents=True, exist_ok=True)
    worktree = WORKTREE_ROOT / job_id
    if worktree.exists():
        return [f"job worktree already exists: {worktree}; inspect it before retrying"]
    created = git_at(BASE_REPO, "worktree", "add", "--detach", str(worktree), "HEAD", check=False)
    if created.returncode != 0:
        return [f"could not create isolated worktree: {created.stderr.strip()[:200]}"]
    REPO = worktree
    return []


def build_prompt(job: dict, feedback: list[str] | None = None) -> str:
    today = time.strftime("%Y-%m-%d")
    prompt = (
        f"Write one research note for this repository.\n\n"
        f"Category: {job['category']}\n"
        f"Level: {job['kind']} — {WORD_TARGETS.get(job['kind'], '1200-1800 words')}\n"
        f"Question: {job['prompt']}\n"
        f"Date: {today}\n"
        f"Job id: {job['id']}\n"
        f"Model: {MODEL}\n\n"
        "Read AGENTS.md first and follow it exactly. Write only the two files it "
        "specifies.\n\n"
        "Search first with several phrasings, then fetch the strongest results. "
        "Only cite a URL you fetched successfully.\n\n"
        "A validator will reject the note unless all of these hold:\n"
        "- every <h2> has an id, including Sources;\n"
        "- every TOC link resolves to one of those ids;\n"
        "- the stylesheet link resolves from the article directory;\n"
        "- only the classes listed in AGENTS.md are used;\n"
        "- there is no <script> and no inline style attribute;\n"
        "- every [n] citation has a matching source entry, and every source is cited."
    )
    if feedback:
        prompt += "\n\nYour previous draft was rejected for these reasons:\n"
        prompt += "\n".join(f"- {problem}" for problem in feedback)
        prompt += "\n\nFix these files in place and re-check them against AGENTS.md."
    return prompt


def run_agent(prompt: str, job_id: str = "job", timeout: int | None = None) -> tuple[bool, str]:
    limit = timeout or TIMEOUT
    binary = shutil.which("opencode")
    if binary is None:
        return False, "opencode is not installed"
    log_dir = Path(
        os.environ.get(
            "RESEARCH_LOG_DIR",
            str(Path(os.environ.get("DATA_ROOT", "/srv/221B-data")) / "research" / "logs"),
        )
    )
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{job_id}.log"
    command = [
        binary,
        "run",
        "--standalone",
        "--agent",
        "research",
        "--model",
        MODEL,
        "--auto",
        prompt,
    ]
    try:
        with log_path.open("w", encoding="utf-8") as handle:
            completed = subprocess.run(
                command,
                cwd=REPO,
                env=agent_environment(REPO),
                stdout=handle,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=limit,
            )
    except subprocess.TimeoutExpired:
        return False, f"agent timed out after {limit} seconds; see {log_path}"
    output = log_path.read_text(encoding="utf-8", errors="replace")
    tail = " ".join(output.strip().splitlines()[-3:])[:400]
    if completed.returncode != 0:
        return False, f"agent exited {completed.returncode}: {tail} (log: {log_path})"
    return True, tail


def run_agent_with_retry(prompt: str, job_id: str, timeout: int) -> tuple[bool, str]:
    """Retry once when the provider briefly reports the model unavailable."""

    ok, note = run_agent(prompt, job_id, timeout)
    if not ok and "Model unavailable" in note:
        log(f"{job_id}: model unavailable, retrying once")
        time.sleep(15)
        ok, note = run_agent(prompt, job_id, timeout)
    return ok, note


def changed_paths() -> list[Path]:
    # -uall lists individual files; without it git collapses a new directory
    # into "content/computing/" and the category check fails.
    lines = git("status", "--porcelain", "-uall").stdout.splitlines()
    paths = []
    for line in lines:
        relative = line[3:].strip()
        if relative:
            paths.append(Path(relative))
    return paths


def collect_article(category: str) -> tuple[Path | None, list[str]]:
    """Find the single HTML/JSON pair the agent wrote under the category."""

    expected_root = Path("content") / category
    paths = changed_paths()
    symlinks = [path for path in paths if (REPO / path).is_symlink()]
    if symlinks:
        return None, [f"agent created a symlink: {', '.join(map(str, symlinks))}"]
    outside = [p for p in paths if not str(p).startswith(str(expected_root) + os.sep)]
    if outside:
        return None, [f"agent wrote outside {expected_root}: {', '.join(map(str, outside))}"]
    html = [p for p in paths if p.suffix == ".html"]
    meta = [p for p in paths if p.suffix == ".json"]
    if len(html) != 1 or len(meta) != 1:
        return None, [f"expected one .html and one .json, found {len(html)} and {len(meta)}"]
    if html[0].stem != meta[0].stem:
        return None, ["html and json file names do not match"]
    return REPO / html[0], []


def remove_job_worktree(job_id: str, *, preserve_draft: bool) -> None:
    """Remove only this job's worktree; optionally archive its content first."""

    global REPO
    if not re.fullmatch(r"[a-f0-9]{8}", job_id):
        REPO = BASE_REPO
        return
    worktree_path = WORKTREE_ROOT / job_id
    if worktree_path.is_symlink():
        raise RuntimeError(f"refusing to remove symlink worktree path for job {job_id}")
    expected = worktree_path.resolve()
    if expected.parent != WORKTREE_ROOT.resolve():
        raise RuntimeError(f"refusing worktree path outside configured root for job {job_id}")
    current = REPO.resolve()
    if current != expected or current == BASE_REPO.resolve():
        REPO = BASE_REPO
        return

    if preserve_draft:
        target = DATA_ROOT / "research" / job_id / "content"
        for path in changed_paths():
            if not path.parts or path.parts[0] != "content":
                continue
            source = REPO / path
            if source.is_symlink() or not source.is_file():
                continue
            relative = Path(*path.parts[1:])
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)

    removed = git_at(BASE_REPO, "worktree", "remove", "--force", str(expected), check=False)
    if removed.returncode != 0:
        raise RuntimeError(f"could not remove job worktree {job_id}: {removed.stderr.strip()[:200]}")
    REPO = BASE_REPO


def publish(article: Path, job: dict) -> tuple[bool, str, str]:
    """Render indexes, commit, and push. Returns (ok, detail, url)."""

    index_paths = render.build_indexes(REPO)
    title = str(json.loads(article.with_suffix(".json").read_text())["title"])
    subject = f"research({job['category']}): {title}"
    article_rel = article.relative_to(REPO)
    metadata_rel = article.with_suffix(".json").relative_to(REPO)
    generated = [path.relative_to(REPO) for path in index_paths]
    git("add", "--", str(article_rel), str(metadata_rel), *(str(path) for path in generated))
    committed = git(
        "-c",
        "user.name=221B Research Worker",
        "-c",
        "user.email=research-worker@221b.invalid",
        "commit",
        "-m",
        subject,
        check=False,
    )
    if committed.returncode != 0:
        return False, f"git commit failed: {committed.stderr.strip()[:200]}", ""
    short = git("rev-parse", "--short", "HEAD").stdout.strip()
    if not has_remote(REPO):
        return False, f"committed {short} in isolated worktree; no origin remote configured", ""
    pushed = git("push", "origin", "HEAD:main", check=False)
    if pushed.returncode != 0:
        return False, f"committed {short} but push failed: {pushed.stderr.strip()[:200]}", ""
    url = ""
    if SITE_URL:
        url = f"{SITE_URL}/content/{job['category']}/{article.stem}.html"
    return True, f"committed {short} and pushed", url


def process(job: dict) -> None:
    job_id = job["id"]
    log(f"{job_id}: {job['kind']} {job['category']} — {job['prompt'][:60]}")
    api(f"/jobs/{job_id}/progress", "POST", {"detail": "preparing the workspace"})

    problems = prepare(job_id)
    if problems:
        api(f"/jobs/{job_id}/result", "POST", {"status": "failed", "detail": "; ".join(problems)})
        log(f"{job_id}: failed — {problems[0]}")
        return

    api(f"/jobs/{job_id}/progress", "POST", {"detail": "running the agent"})
    ok, note = run_agent_with_retry(build_prompt(job), job_id, LEVEL_TIMEOUTS.get(job["kind"], TIMEOUT))
    if not ok:
        # A non-zero exit is not proof of failure: the step cap or a transient
        # fetch error can end the run after the files are written. The
        # validator decides, not the exit code.
        log(f"{job_id}: agent reported a problem — {note}")

    article, problems = collect_article(job["category"])
    if problems or article is None:
        remove_job_worktree(job_id, preserve_draft=True)
        detail = "; ".join(problems)
        if note:
            detail = f"{detail} | agent: {note}"
        api(
            f"/jobs/{job_id}/result",
            "POST",
            {"status": "failed", "detail": detail[:500]},
        )
        log(f"{job_id}: failed — {problems[0]}")
        return

    api(f"/jobs/{job_id}/progress", "POST", {"detail": "validating"})
    problems = validate.validate_article(REPO, article, job["kind"])
    if problems:
        api(f"/jobs/{job_id}/progress", "POST", {"detail": "revising after validation"})
        log(f"{job_id}: retrying — {problems[0]}")
        ok, note = run_agent_with_retry(build_prompt(job, problems), job_id, LEVEL_TIMEOUTS.get(job["kind"], TIMEOUT))
        if not ok:
            remove_job_worktree(job_id, preserve_draft=True)
            api(f"/jobs/{job_id}/result", "POST", {"status": "failed", "detail": note})
            log(f"{job_id}: revision failed — {note}")
            return
        article, problems = collect_article(job["category"])
        problems = problems or (
            validate.validate_article(REPO, article, job["kind"]) if article else []
        )
    if problems:
        remove_job_worktree(job_id, preserve_draft=True)
        api(
            f"/jobs/{job_id}/result",
            "POST",
            {"status": "failed", "detail": "; ".join(problems)[:500]},
        )
        log(f"{job_id}: rejected — {problems[0]}")
        return

    api(f"/jobs/{job_id}/progress", "POST", {"detail": "publishing"})
    ok, detail, url = publish(article, job)
    status = "done" if ok else "failed"
    api(f"/jobs/{job_id}/result", "POST", {"status": status, "detail": detail, "url": url})
    log(f"{job_id}: {status} — {detail}")
    if ok:
        remove_job_worktree(job_id, preserve_draft=False)
    else:
        log(f"{job_id}: preserving worktree for inspection at {REPO}")


def main() -> int:
    if not TOKEN:
        log("WATSON_WORKER_TOKEN is not set")
        return 1
    if not (REPO / "AGENTS.md").is_file():
        log(f"{REPO} does not look like the research repo")
        return 1
    lock_handle = acquire_worker_lock()
    if lock_handle is None:
        log("another research worker holds the lock; refusing a second instance")
        return 1
    api("/jobs/stale/requeue", "POST")
    log(f"watching jobs; repo={REPO} model={MODEL}")
    while True:
        try:
            job = api("/jobs/next/claim?role=research", "POST")
        except RuntimeError as exc:
            log(f"claim failed: {exc}")
            time.sleep(POLL_SECONDS)
            continue
        if job is None:
            time.sleep(POLL_SECONDS)
            continue
        try:
            process(job)
        except Exception as exc:  # a bad job must not kill the worker
            try:
                remove_job_worktree(str(job.get("id", "")), preserve_draft=True)
            except Exception as cleanup_error:
                log(f"{job.get('id')}: cleanup failed — {cleanup_error}")
            log(f"{job.get('id')}: crashed — {type(exc).__name__}: {exc}")
            try:
                api(
                    f"/jobs/{job['id']}/result",
                    "POST",
                    {"status": "failed", "detail": f"worker error: {type(exc).__name__}"},
                )
            except RuntimeError:
                pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
