# AGENTS.md

Working agreement for coding agents and contributors in this repository.

Read this before changing code, infrastructure, or documentation. The goal is
not just to make a change work once; the goal is to leave a reproducible record
that another person or agent can follow.

## Start here

1. `README.md` for scope, status, and roadmap.
2. `docs/architecture.md` for trust boundaries and design decisions.
3. `docs/guide.md` for the canonical build, run, verify, and rebuild procedure.
4. `deploy/manifest.yaml` for stacks, paths, ports, health checks, data, backup,
   and exposure.
5. `docs/221B-build-log.md` for recent decisions and open gaps.

## Non-negotiables

- Private by default. No public admin surfaces and no Tailscale Funnel.
- No secrets, tokens, private keys, real IP addresses, or private hostnames in
  Git or public docs. Use placeholders such as `<serve-hostname>`, `<server>`,
  and `<path>`.
- `watsond` stays bound to localhost. Remote access is Tailscale Serve only.
- Separate tokens per client and bot. Least privilege. No shared-token fallback.
- Runtime data lives outside the repository under `/srv/221B-data`.
- Markdown is canonical. Do not extend or commit the legacy HTML drafts.
- The repository is the source of truth. If it is not documented and checked
  in, it is not reproducible.
- Keep it simple. Do not add a daemon, package, queue, dashboard, or abstraction
  unless it solves a concrete problem.
- Do not rewrite public Git history or push unless explicitly asked.
- Do not run destructive commands or expose a service without explicit approval.

## Reproducibility is part of done

A change that adds or changes an operator action is not complete until the
canonical docs contain:

- prerequisites
- exact commands
- expected result
- verification
- failure recovery or troubleshooting
- security notes

Update `docs/guide.md` in the same change as the implementation. Update
`README.md` or a component README only when it improves discovery; link to the
canonical guide instead of duplicating large sections.

For multi-machine flows, document both paths when they differ:

- the repository is already on the machine
- only a single file or artifact needs to be copied

Use public-safe placeholders in examples. Never include a real token, private
hostname, or internal address in a command sample.

## Runbook shape

Use this order for operational procedures:

1. **Prerequisites** — access, tools, services, and tailnet membership.
2. **Steps** — copy-pasteable commands with expected paths.
3. **Verify** — a command and the expected result.
4. **Troubleshoot** — the common failure modes and what to check.
5. **Security** — what must not be exposed or committed.

Prefer one canonical runbook over several overlapping versions. Keep component
READMEs short and link to the guide.

## Change workflow

1. Inspect `git status` and the existing docs before editing.
2. Make the smallest change that solves the problem.
3. Update `deploy/manifest.yaml` when stacks, paths, ports, health checks, data,
   backup, or exposure change.
4. Add or update tests when behavior changes.
5. Verify locally:

   ```bash
   make test
   make validate
   make doctor
   make health   # when services or compose files changed
   ```

6. If the change is deployed, verify the live service and record the exact
   result. Do not claim verification that was not performed.
7. Update `docs/221B-build-log.md` for meaningful changes, failures, and open
   gaps.
8. Commit in one focused change and leave the working tree clean.

## Definition of done

- [ ] Behavior works and the scope is still small.
- [ ] Manifest and configuration are updated if needed.
- [ ] Canonical docs contain the reproducible procedure.
- [ ] Tests, CI checks, and Compose validation pass.
- [ ] Security boundaries and token scopes were checked.
- [ ] Live verification was done when the change was deployed.
- [ ] Build log records the outcome and any remaining gap.
- [ ] `git status` is clean.

## Scope notes

- The Watson CLI is one stdlib-only Python file. Do not reintroduce packaging
  or a dependency unless there is a real requirement.
- Prometheus, Grafana, and dashboards are approved. Add only the pieces needed
  to answer an operational question; defer extras until they are justified.
- Backup and restore come before any public edge. A restore drill is required
  before exposure.
- Do not prebuild future phases. Add capabilities one concrete need at a time.

## Commit style

Use the existing scoped style:

```text
feat(scope): short imperative summary
fix(scope): short imperative summary
docs: short summary
chore: short summary
```

Keep commits digestible. One capability or one coherent fix per commit.

## When in doubt

Stop and ask before deleting data, changing authentication, exposing a service,
rewriting history, or adding a new long-running component.
