# Project Milestones: Teleop Manager

## v1 Full Data Collection Pipeline (Shipped: 2026-02-11)

**Delivered:** Complete end-to-end data collection pipeline — operators launch the Tauri station app, authenticate, see assigned tasks, record robot demonstration episodes with live camera feeds and teleop controls, and have episodes tracked and uploaded to MinIO. Managers use a web dashboard for task creation, collection assignment, QC review, and fleet monitoring.

**Phases completed:** 0-3, 3.1, 5, 6, 7 (60 plans total; Phase 4 deferred — needs hardware)

**Key accomplishments:**

- FastAPI backend with 12 models, Alembic migrations, JWT auth, Ed25519 station signatures, and batch sync for offline operation
- Tauri + React station app with Verlet frosted-glass design system, live 2x2 camera grid, teleop controls, emergency stop, and keyboard shortcuts
- Cryptographic station identity (Ed25519 keypair, hardware fingerprint, TOFU registration) with four-state auth machine and operator login
- Task-driven recording workflow with S3 multipart upload to MinIO, per-file SHA-256 manifests, offline SQLite queue, and auto-retry
- Episode indexing consistency and upload robustness — filesystem-authoritative indices, gap handling on deletion, failed upload recovery
- Multi-operator fast switching with cached session cards, token refresh, and recording guard on switch
- Bun SPA manager dashboard — task/collection CRUD, station approval, QC review with proxy video, upload monitoring, WebSocket live updates
- Developer onboarding: hardened setup/dev scripts, comprehensive README with prerequisites and troubleshooting

**Stats:**

- 506 files created/modified
- ~38,000 lines of code (Python, TypeScript, Rust)
- 9 phases, 60 plans, ~280 tasks
- 10 days from start to ship (2026-02-01 → 2026-02-11)

**Git range:** `c2be574` → `78c6f9a` (278 commits)

**What's next:** v1.1 Model Evaluation Pipeline (VLA inference, model eval trials, rubric scoring), then v1.2 Hardware Integration (Dora lifecycle, hardware discovery, calibration)

---
