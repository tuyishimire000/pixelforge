# Phase 14: GPU Detection & Model Checkpoint Delivery - Context

**Gathered:** 2026-02-14
**Status:** Ready for planning

<domain>
## Phase Boundary

Station discovers its GPU capabilities and reports them to the API. Managers register VLA model checkpoints (MinIO or HuggingFace Hub). Stations download and cache checkpoints on-demand before eval trials. GPU capability gating prevents incompatible assignments. VLA inference itself is Phase 15; eval trial workflow is Phase 16.

</domain>

<decisions>
## Implementation Decisions

### Model registration flow
- Dedicated top-level Models page in the webapp sidebar (first-class entity, not inline in task wizard)
- Both checkpoint sources from day one: MinIO path and HuggingFace repo_id
- Rich metadata at registration: name, version, model type (e.g. SmolVLA/OpenPI), checkpoint source, min VRAM, description, task compatibility tags, expected input/output shape
- User-entered version string (e.g. 'v1.2', '2025-02-14') — flexible, matches ML team conventions

### Download & caching UX
- On-demand download: triggered when operator selects a model for eval, not pre-fetched
- Blocking modal with progress bar: "Downloading SmolVLA v1.2... 45% (2.1GB / 4.7GB)" — operator waits, can cancel
- Fail immediately on download error (network, corrupt file) — no auto-retry. Operator clicks retry manually when ready
- Integrity check after download (checksum/hash verification)

### GPU capability gating
- Eval features completely hidden on stations with no GPU (invisible, not greyed out). Data collection works unchanged
- VRAM incompatibility blocks download entirely — model doesn't appear as downloadable if station VRAM is insufficient
- API enforces GPU requirements at task assignment time — rejects model_eval task assignment if station can't run the model
- Specific error messages: "Station X has 4GB VRAM, model Y requires 8GB. Assign to a station with sufficient GPU."
- Station picker in webapp shows GPU icon + VRAM next to each station; incompatible stations greyed out
- Non-eval tasks (data collection) unaffected — any station can accept them regardless of GPU
- GPU loss mid-session (driver crash, thermal throttle): show warning in station UI, block new eval trials, but don't interrupt active teleop

### Station GPU info display
- GPU info in existing station info/settings panel (not persistent status bar)
- Show: GPU name, total VRAM, CUDA version, plus live utilization % and VRAM usage
- Heartbeat includes static GPU info at startup plus periodic live VRAM usage and utilization
- Webapp dashboard shows GPU info in station detail view (name, VRAM, current usage) — not in station list

### Claude's Discretion
- Cache management strategy (keep all vs LRU eviction vs manual cleanup)
- GPU capability tiering model (simple min_vram vs named tiers)
- Live stats refresh interval in station UI
- Heartbeat GPU data frequency
- Download progress update granularity
- Hash/checksum algorithm for integrity verification

</decisions>

<specifics>
## Specific Ideas

- Model registration should feel like a form, not a wizard — all fields on one page
- Download modal should be cancellable at any point with partial download cleanup
- GPU info should update in real-time when operator opens the station info panel (not stale from last heartbeat)

</specifics>

<deferred>
## Deferred Ideas

None — discussion stayed within phase scope

</deferred>

---

*Phase: 14-gpu-detection-model-delivery*
*Context gathered: 2026-02-14*
