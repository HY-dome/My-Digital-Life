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
