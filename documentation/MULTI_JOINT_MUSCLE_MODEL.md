# Multi-joint muscle path and torque model

## Scope

The sandbox muscle actuator supports an ordered musculotendon path made from an origin attachment, zero or more skeletal guide points, and an insertion attachment. Each attachment is defined by a rig joint name and a local-space offset. The guide points move with their attached joint and its articulated descendants.

This is a bounded geometric actuator approximation. It is not a validated human musculoskeletal model.

## Path length

For posed world-space path points P0 through Pn, musculotendon path length is the sum of the Euclidean lengths of consecutive segments. The same path is used for fiber-length and fiber-velocity estimates and for geometric moment-arm estimation. With no guide points, the model reduces to the legacy origin-to-insertion segment.

## Multiple joint targets

A profile retains its legacy primary target_joint and torque_axis_xyz. It may additionally define up to 16 joint_contributions, each containing a distinct target_joint and a nonzero local torque_axis_xyz.

Multi-joint contributions require moment_arm_mode = geometric. For each target joint, the local axis is transformed into world space and the signed geometric moment arm is estimated from the central finite difference r = -dL/dtheta.

The current muscle force is projected into a torque vector for each configured target joint. The activation frame stores these per-joint vectors, and the joint dynamics step consumes them independently. The body-control preflight rejects a muscle profile if any target lacks a configured joint dynamics profile.

## Compatibility and persistence

- Profiles without joint_contributions retain the single-target behavior.
- Legacy activation frames with an empty per-joint torque map fall back to target_joint and torque_axis_xyz.
- Migration 0032_multi_joint_muscle_contributions adds profile target definitions and per-frame torque vectors.
- Multi-joint profiles must use geometric moment arms; fixed scalar moment arms are intentionally not copied to additional joints.

## Known limitations

- Guide points are skeletal attachment points, not surface-contact or wrapping constraints.
- The path is a piecewise straight polyline; it does not solve tendon sliding, friction, pulley contact, or collision against bone surfaces.
- One scalar muscle force is shared across all configured joint contributions.
- The force-length and force-velocity curves remain bounded phenomenological approximations, not calibrated Hill-type muscle physiology.
- Joint integration remains a simplified per-joint rotational approximation without a coupled whole-body mass matrix or off-diagonal inertia.
- This system is simulation-only and must not be treated as a controller for real bodies or devices.
