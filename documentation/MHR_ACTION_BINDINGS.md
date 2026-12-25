# MHR Action Binding and Execution Contract

## Purpose

The low-level motion timeline stores and plays captured coefficient keyframes. It does not, by itself, establish that a clip means WALK, SIT, WAVE, or another semantic action. This contract separates data validity from semantic review and execution outcome.

## Current implementation

- `src/mhr-action-contract.ts` resolves an allowlisted action only when an explicit binding exists.
- A binding identifies a clip, MHR model family, clip source, playback policy, and a human semantic-review record.
- The clip is validated against the active 45 identity coefficients, 204 pose parameters, 72 facial-expression coefficients, and the runtime's explicit pose limits.
- Non-IDLE clips must contain changing pose or facial-expression channels.
- `src/mhr-action-execution.ts` defines the lifecycle: `queued -> running -> completed|failed|cancelled`. A queued execution may also be failed or cancelled before it starts. Terminal states cannot be reopened.
- Every lifecycle transition increments a revision. Failure and cancellation require an explanatory reason.

## Semantic review is not automatic

The `human-reviewed` record is an explicit curation assertion, not a machine-verified truth or an authenticated identity claim. The reviewer must inspect the motion in the loaded MHR model and record who reviewed it, when, and what was checked. A label must not be inferred from coefficient changes alone.

The current repository does not ship a pre-authored, semantically reviewed WALK/SIT/STAND/WAVE library. No action is considered available merely because its name appears in the command allowlist.

## Safety and reporting

- `PAUSE` and `STOP` remain safety controls, not motion clips.
- A command accepted by the life-state API is not proof that an MHR clip played.
- An execution may be marked `completed` only after the playback controller reaches its verified completion condition.
- Inference errors, missing bindings, model mismatches, invalid keyframes, and interrupted playback must remain visible as failure or cancellation.
- Synthetic test fixtures exercise the contract only. They are not real MHR asset or motion-quality validation.

## Remaining integration work

1. Add a curated binding registry backed by reviewed runtime captures or validated imports.
2. Connect console requests to the browser-side playback controller.
3. Return execution IDs and lifecycle events to the control console.
4. Verify final-frame application and completion acknowledgement against real MHR assets.
5. Add end-to-end tests with licensed runtime assets and human-reviewed motion clips.

Until those steps are complete, semantic action commands must not be reported as completed body movements.
