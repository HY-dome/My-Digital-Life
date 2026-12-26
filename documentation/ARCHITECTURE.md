# Architecture overview

## System shape

The project is a modular application with a browser client, a Python API, an isolated MHR inference service, and supporting persistence/coordination services.

- **Web client:** React, TypeScript and Three.js own presentation, user interaction and rendering.
- **API:** FastAPI owns life/entity state, authorization boundaries, simulation orchestration and validated sandbox operations.
- **Database:** PostgreSQL through SQLAlchemy models and migrations stores durable entity-scoped records, simulation state, memory, cognition audits, body rigs and pose/dynamics history.
- **Coordination:** Redis is provisioned for transient coordination and scheduling; it is not the source of truth.
- **MHR runtime:** an isolated Python 3.12+ service owns MHR model inference and native topology/deformation responses. It is not the authority for autonomy, user ownership or safety.

## State and command path

1. A user or internal planner supplies a typed request for one life entity.
2. The API resolves ownership and the active simulation.
3. Deterministic validators check lifecycle, schema, bounds, provenance and permission.
4. Proposal-only AI output remains untrusted and cannot directly invoke state-changing executors.
5. Approved sandbox operations update persisted state and revisioned records.
6. The client reads the resulting state and renders it through the appropriate adapter.

WebSocket event streaming and a complete continuously running life scheduler remain pending. The current system should not be described as a completed real-time autonomous loop.

## Human-body data path

The MHR runtime returns parameter metadata, native topology, deformed vertices and global skeleton transforms. The browser's native MHR surface path uses the runtime topology to create and guard its geometry; it must not apply a second skinning pass to vertices that MHR has already deformed.

The API exposes authenticated sandbox simulation and agent-object creation, MHR rig registration, and revision-guarded frame-ingestion routes. After a life instance is created, the browser now bootstraps its sandbox simulation and agent object, registers the first accepted MHR skeleton, and persists subsequent inference skeleton snapshots through a serialized, 500 ms rate-limited queue. Pause and emergency stop disable pending synchronization. The body-kinematics adapter converts MHR global frames into local pose deltas and persists sandbox body poses. It rejects mismatched joint identity/hierarchy, unsupported scale changes and changed parent-relative bone offsets. This remains a constrained snapshot integration, not a general-purpose retargeter or continuous low-latency streaming channel.

The generic LBS/BVH pipeline is separate: it requires explicit bind/current transforms and per-vertex influences. It must not be layered over already-deformed MHR output.

## Cognition and memory

Cognition is a bounded, proposal-only multi-role pipeline. Cycle and proposal audit records are persisted and scoped to the owning entity. Memory retrieval supports lexical search and optional hybrid ranking from explicitly indexed embeddings. External embedding calls require explicit provider use; the default path does not silently transmit memory text.

Memory consolidation candidates remain distinct from factual memory until owner review. Public reviewer administration, a full HTTP review workflow, pgvector-scale retrieval and autonomous skill learning remain incomplete.

## Simulation and safety

The world and body services provide sandbox simulation foundations: persistent sessions, observations/events, deterministic kinematic stepping, articulated rig poses, bounded muscle/joint approximations, root translation, geometric balance estimates and review-gated correction experiments.

These are not a complete biomechanical or multibody physics engine. No physical hardware actuator is connected. Real-world execution remains outside the current runtime boundary and would require independent risk assessment, explicit human authorization, and a separate emergency-stop design.

## Deployment and verification

Docker Compose provisions the web app, API, PostgreSQL, Redis and optional MHR runtime. Local ports are loopback-bound by default. Production exposure is not recommended until authentication hardening, HTTPS, rate limiting, session lifecycle controls and a security review are complete.

GitHub Actions defines API, web, container, human-asset-audit and MHR-contract jobs. Recent runs reported failures before runner allocation: runner ID was zero and no job steps/logs were created. Those results do not establish that tests failed or passed. Reproducible CI execution and runtime smoke testing remain release gates.
