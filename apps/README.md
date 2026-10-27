# Apps

Deployable applications built for 221B live here. Third-party stacks belong in
`core/` or `modules/`; the Watson control plane belongs in `control/`.

Each app should have:

- a `README.md`
- a `Dockerfile` or `docker-compose.yml`
- a health endpoint
- an entry in `deploy/manifest.yaml`
- a data path under `${DATA_ROOT}/apps/<name>`

The first reference app will be `hello-world`. It is intentionally small and
exists to prove the build, deploy, health-check, backup, and rollback path.
