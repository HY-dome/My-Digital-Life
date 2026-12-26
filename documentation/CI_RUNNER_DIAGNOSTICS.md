# GitHub Actions runner diagnostics

Last inspected: 2026-12-26 (UTC)

## Observations

- Repository: `HY-dome/My-Digital-Life`
- Branch: `develop`
- Workflow: `.github/workflows/ci.yml` (workflow ID `467273079`, state `active`)
- Run: `51824564053`, head commit `b6cabf78b330e0590bc48d4a87ceffd96b4dbf0d`
- The initial attempt and the failed-jobs retry both ended with all five jobs marked `failure`.
- For all five jobs in both attempts, GitHub reported `runner_id: 0`, an empty runner name, and zero execution steps.
- Job logs were unavailable because the log-download endpoint returned `BlobNotFound`.
- The workflow definition is present and active. This evidence does not establish a source-code test failure: no test or build step ran.

## Follow-up after physics regression-test commit

- Follow-up run: `51826139584`, triggered by commit `4f9371752b28a618dcc23d90d21bd34af6cc835b`.
- All five jobs again completed as failures within seconds, with `runner_id: 0`, empty runner names, and empty step lists.
- This run therefore also provides no evidence that the source tests or builds executed.
- The associated source change fixes center-of-mass offset scaling and adds a regression test; its test result remains unverified until a runner executes the workflow.

## Interpretation

The observed failure occurs before a GitHub-hosted runner executes workflow steps. It is therefore an Actions runner allocation / repository Actions availability problem until proven otherwise, not a valid failing test report.

Do not mark any test suite as passed or failed based on these runs. Do not change application code merely to address this infrastructure symptom.

## Recovery checklist

1. In the repository's GitHub Actions UI, inspect the run details and any account or repository Actions usage/billing restrictions.
2. Confirm GitHub-hosted runners are permitted for this private repository and that the account has available Actions minutes / billing eligibility.
3. Check GitHub Actions service status if runner allocation remains unavailable.
4. Once runner allocation works, rerun the existing CI workflow without changing the workflow's test commands.
5. Record the actual job logs and per-step outcomes. Only then classify API tests, web tests/build, container smoke tests, human-asset audit, and MHR contract tests.

## Safety rule

The application must remain in simulation-only mode with autonomy disabled by default. A missing CI runner is not a reason to bypass tests, disable safety checks, or claim release readiness.

## Follow-up after muscle-to-joint pipeline test

- Follow-up run: `51827229862`, triggered by the muscle-to-joint regression-test addition.
- All five jobs failed before executing any workflow step; each job reports `runner_id: 0`, an empty runner name, and an empty step list.
- The new integration test is committed but has not been executed by CI. Its expected behavior must not be treated as verified until a runner executes it.


## Follow-up after browser-to-API MHR snapshot synchronization

- Latest observed run: `51904713832`, triggered by commit `ef843899ee4d0b73c90e71642122cb43f5e55a0c`.
- All five jobs (`api`, `web`, `containers`, `mhr-contract`, and `human-asset-audit`) completed as failures before runner allocation.
- Every job reported `runner_id: 0`, no runner name, and zero execution steps.
- The new browser bootstrap, MHR skeleton callback, rate-limited persistence queue, and strict skeleton metadata regression tests therefore remain unexecuted by CI. This run is not evidence of a source-code test failure or success.


## Follow-up after body-action safety validation hardening

- Follow-up runs for commits `ae249550b174f05aff2f1ced363ce81815f5f40d`, `8d8aec71138163778bf64235e2a1c8ffe81b1775`, `9e1749d6bff7af69fbef51bfad21479823de82b8`, and `f18ed77a5cdcd28efe56522c250e039fd8be6902`.
- The latest run is `51920810314`, triggered by `f18ed77a5cdcd28efe56522c250e039fd8be6902`.
- All five jobs again completed as failures before runner allocation. Each job reports `runner_id: 0`, an empty runner name, and zero execution steps.
- The new body-action revision, numeric-boundary, and overflow regression tests therefore remain unexecuted by GitHub Actions. These results do not establish a source-code test failure or success.
- The application safety gate was hardened to reject invalid current/expected/balance pose revisions, negative or non-finite muscle excitations, non-positive durations, invalid force limits, and aggregate numeric overflow. The code and tests were committed to `develop` and read back from the branch; runtime test results remain pending runner availability.
