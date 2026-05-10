# Ego Segment Extraction & HaMeR Workflow — Implementation Plan

## Goal

Enable managers to: **extract useful segments** (using MediaPipe intervals) → **reject bad content via QC** → **run HaMeR on desirable segments only**. Optimize for efficiency (minimal clicks, no wasted compute) and quality (visual verification before extraction).

**Flow-through speed is critical** — batch review should be keyboard-driven with automatic triggers where possible.

---

## Inspiration: ego-recorder Viewer & Annotation Viewer

**ego-recorder viewer** (Tauri, `verlet-robotics/ego-recorder`):
- Scrubbable H.264 RGB playback
- Activity analysis with color-coded scores (EgorecScanner)
- **One-click prune** — move low-activity to `.pruned/`
- **One-click splice** — extract active segments
- Curation pipeline: QC, intervals, stage, label, cluster (QC/intervals native)
- Metadata panel (camera intrinsics, session info)

**Annotation viewer** (`annotation/viewer`):
- Auto-select first episode on load
- Video + timeline below (SegmentBar), click bar → video seeks
- **Auto-save** (1s debounce) — no explicit save button
- Keyboard: `[`/`]` prev/next episode, `S` split, `M` merge, `Del` delete
- Video `onTimeUpdate` → playhead; timeline click → `seekToFrame`
- Current-segment overlay badge on video
- Sidebar with episode list, segment inspector

**Takeaways for ego webapp:**
- Timeline directly below video (like annotation viewer)
- One-click actions (extract, HaMeR) — no confirm dialogs for common path
- Auto-trigger intervals when landing on approved episode with no intervals job
- Keyboard-driven: `[`/`]` prev/next, `E` extract, `A`/`F`/`R` QC
- Auto-advance to next episode after QC approve (optional, user pref)
- Smart defaults: "Select all" intervals by default, or "Select top N by hand_presence"

---

## Current State Analysis

### Episode Review Page

| Component | What exists | Gaps |
|-----------|-------------|------|
| Video player | Proxy playback, presigned URL | No timeline below video; no seek-from-interval |
| QC | Approve / Flag / Reject | ✅ Sufficient |
| Processing panel | Dropdown + Run, flat job list | No intervals viewer; no "extract selected"; no HaMeR-on-segment |
| Jobs | List by pipeline_type, status, Download | Intervals job shows "Download" but no parsed display |

### Data Flow

- **Intervals output**: `intervals.json` → `{ proposals, intervals }` where each interval: `{ start_s, end_s, duration_s, hand_presence_fraction }`
- **Segments stage**: Config `{ start_s, end_s }` → extracts one clip → `segment.egorec` at `processing/{job_id}/segment.egorec`
- **HaMeR**: Not implemented. Would need `input_url` → segment .egorec (not episode .egorec)
- **Jobs**: Always tied to `episode_id`; input always `episode.s3_key`. No `input_key` override for segment outputs.

### Reusable UI

- `SegmentBar` + `timeline-store`: For annotation editor (vocabulary labels, editable segments)
- `SyncVideoPlayer`: `seekToTime(seconds)`, `onTimeUpdate`
- `hashColor` from `color-utils`: Distinct colors for segments
- Pattern: timeline below video, click bar → seek

---

## Efficiency Principles

1. **QC gates early** — Reject before running intervals; don’t run intervals on rejected episodes.
2. **Batch operations** — One API call to create N segment jobs from N selected intervals.
3. **Minimal clicks** — Select intervals → "Extract selected" → one action.
4. **HaMeR only on segments** — Never run HaMeR on full episodes when segments exist; avoid GPU waste.
5. **Visual verification** — Timeline + video sync so user confirms segments before extract.

---

## Quality Principles

1. **Intervals as suggestions** — User can deselect low-confidence intervals (e.g. low `hand_presence_fraction`).
2. **QC before processing** — Block or warn when running intervals on flagged/rejected episodes.
3. **Clear lineage** — Segment jobs reference source episode + source interval (for debugging, re-runs).

---

## Proposed Workflow (User Journey)

```
1. Land on episode → QC first (Approve / Flag / Reject)
   - [ ] / [ ] prev/next episode (keyboard)
2. If rejected → done, optionally auto-advance to next
3. If approved/flagged → AUTO-RUN intervals (if no completed intervals job)
4. When intervals complete → Intervals timeline appears below video (click → seek)
   - Default: all intervals selected (or "top N" by hand_presence_fraction)
5. User optionally deselects bad intervals; scrubs to verify
6. "Extract selected" (E) → batch create segment jobs (one click)
7. Segment jobs complete → list with "Run HaMeR" per segment
8. "Run HaMeR" or "Run HaMeR on all" → one-click
9. After approve → optional auto-advance to next episode
```

## Automation & Fast-Flow

| Trigger | Action | Rationale |
|---------|--------|-----------|
| Episode load, QC passed/flagged, no intervals job | Auto-run intervals | No extra click; user expects to see intervals |
| Intervals complete | All intervals selected by default | Most episodes: keep all; user deselects outliers |
| QC Approve | Optional: auto-advance to next episode | Batch review: A → next → A → next |
| Keyboard `E` | Extract selected | No mouse to button |
| Keyboard `[` `]` | Prev/next episode | Stay on keyboard; dataset list in sidebar |
| Extract 1 interval | Single segment job | No batch overhead for one segment |
| "Run HaMeR on all segments" | Batch create N HaMeR jobs | One click instead of N |

---

## Implementation Plan

### Phase 1: Layout + Intervals Timeline & Video Sync

**Goal:** Reorganize to video-above-timeline layout (annotation-viewer style); show intervals when complete; click-to-seek. Auto-run intervals when landing on approved episode with no intervals.

**Backend**

- `GET /jobs/{id}/output` or reuse presign: client fetches `intervals.json`, parses it.
- No change required if presign works for JSON (it does).

**Frontend**

- New `IntervalsTimeline` component:
  - Props: `intervals: Array<{start_s, end_s, duration_s, hand_presence_fraction}>`, `duration_s`, `onSeek?`
  - Renders horizontal bars (proportional to duration), one per interval.
  - Click bar → `onSeek(interval.start_s)` (bubbles to video `seekToTime`).
  - Optional: distinct color per interval via `hashColor(index)`.
- `IntervalsPanel` (replaces/flows from "intervals" job row):
  - When intervals job is completed: fetch JSON via presign, parse, render `IntervalsTimeline`.
  - Wire `onSeek` to video ref’s `seekToTime`.
- **Video ref:** Add ref + `seekToTime(seconds)` helper. Layout: video top, timeline directly below (like annotation viewer).
- **Auto-run intervals:** On load, if QC passed/flagged and no completed intervals job → auto-create intervals job (configurable).
- **Episode list sidebar:** When navigated from dataset (e.g. `/ego/{datasetId}` → `/ego/episodes/{id}`), show episode list in sidebar for `[`/`]` prev/next. Pass `?from=dataset` or store dataset context.

**Deliverable:** Video + intervals timeline below; click interval → seek; optional auto-run; keyboard nav.

---

### Phase 2: Interval Selection & Batch Segment Extraction

**Goal:** Select intervals → one action to extract all as segment clips.

**Backend**

- New endpoint: `POST /episodes/{episode_id}/extract-segments`
  - Body: `{ interval_ids?: string[], intervals: Array<{ start_s, end_s }> }`
  - Creates N `EgoProcessingJob` (pipeline_type=segments, config={start_s, end_s}) for each interval.
  - Enqueues each.
  - Returns `{ jobs: EgoProcessingJob[] }`
- Alternative: extend `POST /episodes/{id}/process` to accept `intervals: [{start_s,end_s}]` and create N jobs in one call. Same idea.

**Frontend**

- Add selection state to `IntervalsTimeline` (or parent):
  - Each interval is selectable (checkbox or click toggles).
  - "Select all" / "Deselect all" for efficiency.
  - Optional: sort by `hand_presence_fraction` desc, "Select top N" or threshold.
- "Extract selected" button → calls `extract-segments` with selected `[{start_s, end_s}]`.
- Show created segment jobs in Processing panel (filter by pipeline_type=segments) or new "Extracted segments" section.

**Deliverable:** Select intervals → Extract → N segment jobs created; jobs visible in UI.

---

### Phase 3: Jobs from Segment Outputs (HaMeR Input Override)

**Goal:** Run HaMeR (and other pipelines) on segment .egorec files, not just episode .egorec.

**Backend**

- Schema: Add optional `input_key?: string`, `input_bucket?: string` to `EgoProcessingJobCreate` (and batch).
- Model: Add nullable `input_key` column to `EgoProcessingJob` (migration).
- `create_processing_job`: Accept `input_key`; when set, validate it’s under `processing/` (or allowlist) and resolve bucket (from job’s episode’s dataset, or explicit).
- `dispatch_processing_job`: If `job.input_key` is set, use it for `input_url` instead of `episode.s3_key`. Otherwise keep current behavior.
- New route or overload: `POST /episodes/{episode_id}/process` with body `{ pipeline_type: "hand_tracking", input_key: "processing/{segment_job_id}/segment.egorec" }`.
- Authorization: Ensure `input_key` is either (a) under `processing/{job_id}/` where `job.episode_id` matches, or (b) a segment job output that belongs to this episode’s dataset.

**Deliverable:** Can create a HaMeR job whose input is a segment output R2 key.

---

### Phase 4: Extracted Segments List & HaMeR Trigger

**Goal:** List extracted segments; one-click HaMeR per segment or "Run HaMeR on all".

**Frontend**

- "Extracted segments" section:
  - Show segment jobs (pipeline_type=segments) for this episode.
  - Per completed segment: `output_key`, duration from `output_metadata`.
  - Actions: Download segment, **Run HaMeR** (single).
  - **"Run HaMeR on all"** button → batch create N HaMeR jobs (one click).
- Single: `createProcessingJob(episodeId, { pipeline_type: "hand_tracking", input_key })`.
- Batch: new `POST /episodes/{id}/run-hamer-on-segments` with `segment_job_ids[]` or infer from completed segment jobs.

**Backend**

- `create_processing_job` supports `input_key` (Phase 3).
- Optional: batch endpoint for "Run HaMeR on all completed segments".

**Deliverable:** Per-segment HaMeR + "Run HaMeR on all"; fast batch path.

---

### Phase 5: QC Gating, Keyboard Shortcuts & Polish

**Goal:** Enforce QC-before-processing; full keyboard flow; optional auto-advance.

**Frontend**

- **QC gating:** Rejected → disable/hide intervals+extract. Approved/flagged → allow.
- **Keyboard shortcuts (annotation-viewer style):**
  - `A` Approve, `F` Flag, `R` Reject (existing)
  - `[` / `]` Prev/next episode (episode list in sidebar when from dataset — Phase 1 layout)
  - `E` Extract selected intervals (when timeline focused)
  - `Esc` Back to dataset
- **Defaults:** Intervals timeline — all selected by default; user deselects outliers.
- **Auto-advance:** After QC Approve, optionally advance to next episode (user pref or shift+click).
- **Toasts:** "Extracting N segments…", "Running HaMeR on N segments…"; refetch on complete.

**Deliverable:** QC gates; full keyboard flow; minimal clicks.

---

### Phase 6: HaMeR Pipeline (GPU Worker)

**Goal:** Actually run HaMeR on RunPod GPU.

**Scope:** Separate from UI. Requires:

- RunPod GPU endpoint, Docker image with HaMeR.
- Handler: read input .egorec (from `input_url`), run HaMeR, upload keypoints parquet.
- Webhook callback handling (already in place).

**Deliverable:** HaMeR jobs complete and produce downloadable keypoints.

---

## Summary: Build Order

| Phase | What | Effort |
|-------|------|--------|
| 1 | Intervals timeline + video sync | 2–3 days |
| 2 | Interval selection + batch extract API + UI | 1–2 days |
| 3 | input_key override for jobs (DB + API) | 1 day |
| 4 | Segments list + "Run HaMeR" per segment | 1 day |
| 5 | QC gating + polish | 0.5 day |
| 6 | HaMeR GPU worker | 3–5 days (separate stream) |

**Phases 1–5** deliver the full UI workflow; users can extract segments and trigger HaMeR (which will queue until Phase 6 is done). **Phase 6** is the GPU backend.

---

## API Summary

| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET | `/jobs/{id}/output-presign` | (exists) Fetch intervals.json |
| POST | `/episodes/{id}/extract-segments` | Batch create segment jobs from `[{start_s,end_s}]` |
| POST | `/episodes/{id}/process` | Extended: optional `input_key` for HaMeR on segment |
| POST | `/episodes/{id}/run-hamer-on-segments` | (optional) Batch create HaMeR jobs for all completed segment outputs |

---

## Data Model Change

- `EgoProcessingJob`: add `input_key TEXT NULL` — when set, used instead of episode.s3_key for dispatch.

---

## EgoSegment Storage (implemented)

Segments are long-term curated data; episodes may be pruned, segments are kept.

### Table: `ego_segments`

| Column | Type | Notes |
|--------|------|-------|
| id | UUID | PK |
| episode_id | FK | source episode |
| dataset_id | FK | denormalized for path |
| source_job_id | FK | EgoProcessingJob that produced this segment (nullable) |
| start_s | float | clip start |
| end_s | float | clip end |
| duration_s | float | end - start |
| s3_key | text | null until job completes |
| file_size_bytes | bigint | from job metadata |
| status | varchar | pending → ready | failed |
| created_at, updated_at | timestamptz | |

### Storage path

`segments/{dataset_id}/{episode_id}/{segment_id}/segment.egorec`

Extract flow:

1. User selects intervals → POST `/episodes/{id}/extract-segments` with `{ intervals: [{start_s, end_s}] }`.
2. For each interval: create `EgoSegment` (status=pending), create `EgoProcessingJob` (pipeline_type=segments) with `config.output_prefix = segments/{dataset_id}/{episode_id}/{segment_id}/`.
3. Worker uploads to that prefix; callback updates `EgoSegment` s3_key, status=ready, file_size_bytes.

### Endpoints

- `POST /episodes/{id}/extract-segments` — create EgoSegments + jobs, return segments.
- `GET /episodes/{id}/segments` — list segments for an episode.
