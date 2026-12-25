# Test report

## Current status

No application test suite has been run yet because the executable application scaffold has not been committed.

## Required v0.1.0 verification

- [ ] Web client installs and builds
- [ ] API starts and health endpoint responds
- [ ] WebSocket connects and receives lifecycle events
- [ ] Character model loads in the browser
- [ ] Idle, walk, turn, sit, stand, wave, and look actions execute
- [ ] Invalid commands are rejected
- [ ] Autonomy is disabled by default
- [ ] Pause and emergency stop interrupt pending autonomous work
- [ ] State snapshot save and restore
- [ ] Docker Compose startup and shutdown
- [ ] Browser end-to-end smoke test

Results must include command, environment, date, pass/fail, and relevant logs.


## 2026-12-25 update — MHR safety and execution synchronization

The develop branch now includes an abortable native MHR surface gate, global PAUSE/RESUME/STOP/RESET wiring, and backend execution-event synchronization. Added coverage for in-flight inference aborts, late-response rejection, reset-only recovery, pause/resume control semantics, execution revision ordering, idempotent event replay and STOPPED-state preservation.

GitHub Actions run #457 for commit `9eb2d773b307a671c395b583128cc36bd1137495` reported all five jobs as failed immediately with empty step summaries; log retrieval returned `BlobNotFound`. This is an infrastructure/diagnostic limitation, not evidence that the test assertions passed or failed. The latest changes therefore remain unverified by CI until a run with readable job steps/logs completes.


Additional CI diagnostics: the latest Actions run (#463, commit d1e740906f10d7e7ed765fb81fc0862aab3a5d3b) returned five failed jobs with empty steps, runner_id 0, and an empty runner_name. Each job started and completed within approximately 5–7 seconds without a registered runner. This strongly indicates the Actions runner was not provisioned; no application test command is shown as having executed. Do not treat these job conclusions as a code-test verdict.
