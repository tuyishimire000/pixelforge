# Teleop Manager

## What This Is

A multi-component robotics teleoperation management platform for coordinating robot data collection at scale. Operators use a Tauri desktop app to control robot arms via Dora dataflow, view live camera feeds, record demonstration episodes, and upload datasets to MinIO — all with cryptographic station identity, offline resilience, and multi-operator support. Managers use a web dashboard to create tasks, assign collections, approve stations/operators, review QC results, and monitor upload progress across the fleet.

## Core Value

An operator can sit down at a station, see their assigned task, record robot demonstration episodes, and have those episodes tracked and uploaded without friction. If the recording and upload pipeline doesn't work end-to-end, nothing else matters.

## Requirements

### Validated

- ✓ IPC protocol with versioned envelope, 18 message types, lease management — Phase 0
- ✓ Golden JSON schema with CI drift detection and round-trip tests — Phase 0
- ✓ Dummy camera + robot nodes for simulation testing — Phase 0
- ✓ Full-stack test dataflow (test_full_stack.yaml) — Phase 0
- ✓ FastAPI backend with async SQLAlchemy, 12 database models — Phase 1
- ✓ JWT auth with refresh tokens and role-based access (manager/operator/admin) — Phase 1
- ✓ Ed25519 station identity with TOFU registration, signature verification — Phase 1
- ✓ CRUD endpoints for tasks, collections, episodes, stations, models, trials — Phase 1
- ✓ State machines for collection, episode, upload, and QC lifecycles — Phase 1
- ✓ Dora dataflow operators: leader, follower, teleop_controller, recorder, camera, control, dummy_robot — existing
- ✓ Rust teleop recorder with H.264 encoding, Parquet writing, LeRobot v2.1 format — existing
- ✓ Alembic migrations for all 12 models with approval_status, user approval — v1
- ✓ Upload, QC, and trial CRUD routers — v1
- ✓ Batch sync push endpoint with Ed25519 station auth — v1
- ✓ Tauri station app with Verlet design system (frosted-glass, shadcn, dark/light theme) — v1
- ✓ Rust IPC client with Unix socket, dual wire format, auto-reconnect — v1
- ✓ Live 2x2 camera grid with pull-based frame delivery — v1
- ✓ Teleop controls, emergency stop, lease management — v1
- ✓ Recording start/stop/discard with keyboard shortcuts (Space, Escape, Ctrl+E, F1) — v1
- ✓ Ed25519 keypair generation, hardware fingerprint, OS keychain storage — v1
- ✓ TOFU station registration, X-Station-Signature on all requests — v1
- ✓ Four-state auth machine with setup wizard, operator login, JWT persistence — v1
- ✓ Task queue UI with collection selection, recording parameter pre-fill — v1
- ✓ S3 multipart upload to MinIO with per-file SHA-256 manifests — v1
- ✓ SQLite upload queue with offline API call persistence and auto-drain — v1
- ✓ Background heartbeat every 5s with fleet versioning — v1
- ✓ Filesystem-authoritative episode indexing with deletion gap handling — v1
- ✓ Streaming video encoding (ffmpeg per camera, <2s finalize) — v1
- ✓ Upload failure recovery with startup reconciliation against MinIO — v1
- ✓ Multi-operator fast switching with cached session cards — v1
- ✓ Bun SPA manager dashboard with Verlet design system — v1
- ✓ Task/collection CRUD with 4-step wizard and bulk operator assignment — v1
- ✓ Station fleet monitoring with heartbeat status and approval workflow — v1
- ✓ QC review queue with side-by-side proxy video viewer and batch mode — v1
- ✓ Upload monitoring with per-station summaries and retry — v1
- ✓ User management with approval workflow — v1
- ✓ WebSocket live updates for dashboard — v1
- ✓ Hardened setup/dev scripts with progress feedback — v1
- ✓ Comprehensive README with prerequisites and troubleshooting — v1

### Active

- [ ] VLA inference node wrapping LeRobot's PreTrainedPolicy (supports SmolVLA, ACT, PI0, GR00T, etc.)
- [ ] GPU detection and capability tiering in station app
- [ ] Model checkpoint delivery (S3/MinIO upload + HuggingFace Hub pull)
- [ ] Autonomous model eval trials with operator success/failure + rubric scoring
- [ ] Standard + client-defined rubric scoring dimensions
- [ ] Webapp model registry and trial management pages
- [ ] Eval dashboard analytics (success rates, rubric breakdowns, convergence)
- [ ] Eval-aware task wizard (model_eval task type with model selection, criteria, rubric config)

### Backlog

- [ ] Dora dataflow lifecycle: hardware discovery (CAN/cameras), dynamic YAML generation, process management
- [ ] Joint offset compensation: home-position recalibration for encoder drift, per-joint offset applied during teleop
- [ ] CAN bus & camera setup: pre-Dora interface discovery, session startup UI
- [ ] Recording improvements: RAM monitoring, no-drop video queue, faster status broadcasts, episode stats
- [ ] QC analysis pipeline: automated smoothness scoring, anomaly detection
- [ ] DAgger workflow: robot-gated intervention, uncertainty estimation, corrective data collection

## Current Milestone: v1.1 Model Evaluation Pipeline

**Goal:** Enable clients to upload VLA checkpoints and have operators run autonomous evaluation trials with standardized + custom rubric scoring, so clients can assess policy quality without managing their own hardware.

**Target features:**
- VLA inference Dora operator wrapping LeRobot's native PreTrainedPolicy (supports any LeRobot policy without code changes)
- GPU detection and capability tiering (auto-disable VLA features on no-GPU stations)
- Model checkpoint delivery (client uploads to MinIO, or system pulls from HuggingFace Hub)
- Autonomous eval trial lifecycle (policy drives robot, operator judges + scores)
- Standard rubric dimensions (success, smoothness, speed) + client-defined custom rubrics
- Webapp model registry, trial management, and eval analytics pages
- Station eval UI (model loading, trial controls, real-time inference stats)

### Out of Scope

- DAgger workflow — next milestone (depends on VLA inference being stable)
- Uncertainty estimation / ensemble inference — DAgger prerequisite, deferred
- Automated success/failure detection — requires per-task ML classifiers, manual judging sufficient for v1.1
- Model training infrastructure — clients train their own models, we only evaluate
- Dataflow orchestration / remote management — future milestone
- Mobile app — desktop-only platform
- Cloud deployment — self-hosted on-premise with MinIO
- LeRobot v3.0 native output — v2.1 with conversion step sufficient
- 3D robot visualization / joint plots — developer tooling (use Foxglove)

## Context

**Shipped v1** with ~38,000 LOC across Python (API), TypeScript (station + dashboard), and Rust (IPC client, recorder).

**Tech stack:**
- API: Python / FastAPI + async SQLAlchemy + PostgreSQL + Alembic
- Station: Tauri v2 + React 19 + TypeScript + Vite + Tailwind v4 + Verlet/shadcn + Zustand
- Dashboard: Bun + React 19 + TypeScript + Tailwind v4 + Verlet/shadcn + TanStack Query
- Dataflow: Dora framework + Python operators + Rust recorder
- Storage: MinIO (S3-compatible)

**Known issues:**
- Phase 4 (Dora Dataflow Lifecycle) deferred — operators must manually start Dora via CLI
- Old recordings (pre-streaming-encoder) have incompatible parquet schema
- QC and upload dashboard features lack runtime validation with live data
- Operator badge dropdown styling gap (cosmetic, Plan 05-03)

## Constraints

- **Tech Stack (Station):** Tauri v2 + React 19 + TypeScript 5.8 + Vite 7 + Tailwind v4 + Verlet/shadcn — established
- **Tech Stack (API):** Python / FastAPI + async SQLAlchemy + PostgreSQL — established
- **Tech Stack (Dashboard):** Bun + React 19 + TypeScript + Tailwind v4 + Verlet/shadcn — established
- **Tech Stack (Dataflow):** Dora framework + Python operators + Rust recorder — existing, do not modify
- **Design System:** Verlet (frosted-glass, pink accent, DM Sans/DM Serif Display/JetBrains Mono) — mandatory for all UI
- **Wire Protocol:** IPC uses dual format (newline-delimited JSON client→server, length-prefixed server→client) — established
- **Dataset Format:** LeRobot v2.1 — existing recorder writes this, convert to v3.0 before training
- **Object Storage:** MinIO (self-hosted S3-compatible) — established

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| Verlet design system over daisyUI | Premium frosted-glass aesthetic, consistent shadcn ecosystem, reusable across station + dashboard | ✓ Good — cohesive look across both apps |
| Split Phase 2 into 2a/2b | Station app is largest greenfield work, splitting reduces risk | ✓ Good — enabled incremental validation |
| MinIO for dataset storage | S3 multipart with per-chunk integrity, presigned URLs for streaming | ✓ Good — reliable upload pipeline |
| Simulation-first development | Develop against test_full_stack.yaml, no hardware needed | ✓ Good — enabled 10-day milestone |
| Bun SPA for dashboard (not Next.js) | Simpler for internal tool, faster builds, consistent Verlet setup | ✓ Good — 16 plans in 2 days |
| LeRobot v2.1 with v3.0 conversion | Don't disrupt recorder for format change | ✓ Good — validated pipeline works |
| Streaming video encoding | ffmpeg per camera, pipe JPEG during recording | ✓ Good — <2s finalize vs minutes |
| Filesystem-authoritative episode indexing | max(parquet files) + 1, not counter-based | ✓ Good — handles deletion gaps naturally |
| Per-operator JSON session files | Not SQLite, matches existing pattern, debuggable | ✓ Good — fast switching works |
| PUT-style collection assignment | Idempotent bulk replace for many-to-many | ✓ Good — clean API design |
| Phase 4 deferred to post-v1 | Needs physical hardware unavailable during milestone | ✓ Good — now scheduled for v1.2 |
| Model eval before hardware | Clients need eval capability now; GPUs available; hardware integration can wait | — Pending |
| LeRobot-native inference | Use LeRobot's PreTrainedPolicy directly instead of custom adapter layer — supports 11+ model families out of the box | — Pending |
| S3 + HF Hub model delivery | Support both upload paths to accommodate different client workflows | — Pending |

---
*Last updated: 2026-02-13 after v1.1 Model Evaluation Pipeline milestone start*
