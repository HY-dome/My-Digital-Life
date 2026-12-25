# Test and verification report

Last reviewed: 2026-12-25
Target branch: `develop`
Current verification status: **not yet verified by a functioning CI runner**

## Implemented prototype checks

The repository contains a runnable React/Vite web application, a FastAPI lifecycle API, a CPU-first MHR adapter, Docker Compose services, and automated test suites.

Recent implementation coverage includes:

- Abortable MHR surface inference with late-response rejection.
- Global PAUSE / RESUME / STOP / RESET safety gating.
- Backend execution IDs, legal execution transitions, monotonic revisions, idempotent replay, and stale-event rejection.
- MHR adapter fake-model tests for vertex encoding, topology, 127-joint serialization, parameter metadata, hierarchy validation, and vertex limits.
- API tests for lifecycle controls and execution-state synchronization.
- Web unit tests and production build commands in CI.
- GLB audit and MHR asset preflight command checks in CI.

These are test definitions and implementation claims, not a statement that the latest commit has passed those tests.

## Runtime entry point and deployment safety changes

- The canonical MHR ASGI application is `services/mhr-runtime/app.py`, launched by the container as `app:app`.
- Removed the unused divergent `services/mhr-runtime/app/main.py` and duplicate `services/mhr-runtime/app/schemas.py` implementations.
- The Docker image build now also runs the skeleton serialization unit tests.
- The default Compose web port is now published only on `127.0.0.1`; API, MHR, PostgreSQL, and Redis ports are also loopback-bound.
- The application still has no user authentication, durable application database integration, or production-grade remote-access boundary. Do not expose it directly to the public internet.

## Latest CI evidence

- Latest reviewed commit before this report update: `543e718b5f370075f9b95df2d9cd4fbf02e59568`.
- GitHub Actions run #476: all five jobs (`api`, `web`, `human-asset-audit`, `mhr-contract`, `containers`) concluded `failure`.
- The jobs API returned no step summaries; fetching a job's steps returned an empty array. No test command output or job logs were available.
- Earlier run #463 also returned empty steps, `runner_id: 0`, and an empty runner name, which is strong evidence of runner provisioning failure for that run. The same no-step pattern persists through run #476.
- Therefore, run #473 is **not a valid code-test verdict**. It does not establish that the code passed or failed.
- No independent local test execution has been performed in this review session.

## Required verification before declaring a release candidate

- [ ] Obtain a functioning GitHub-hosted runner or execute the documented suites in a controlled local environment.
- [ ] Run API tests and record exact output.
- [ ] Run web unit tests and production build.
- [ ] Run MHR contract and skeleton serialization tests.
- [ ] Run human-asset audit tooling.
- [ ] Build the MHR runtime Docker image and validate Compose configuration.
- [ ] Start Compose and smoke-test the web/API routes.
- [ ] Test with legally obtained, real MHR LOD 1 assets; fake-model tests do not validate real asset compatibility.
- [ ] Perform browser visual/anatomical review of the resulting human mesh and pose behavior.
- [ ] Reconcile README, development guide, roadmap, and release notes with the verified implementation.

A verification record must include the exact commit, command, environment, date, pass/fail result, and relevant output. Never mark a check as passed based only on a workflow conclusion without readable execution evidence.
