# Ensemble VLM Pipeline — Complete Module Documentation

**Generated:** 2026-02-21
**Purpose:** Exhaustive documentation of the ensemble VLM annotation pipeline for LLM context during code restructuring.

---

## Table of Contents

1. [Architecture Overview](#1-architecture-overview)
2. [Schemas (Data Types)](#2-schemas)
3. [Broker & Tasks](#3-broker--tasks)
4. [Pipeline Orchestrator](#4-pipeline-orchestrator)
5. [Proprioception Extraction](#5-proprioception-extraction)
6. [Frame Sampler](#6-frame-sampler)
7. [Embedding](#7-embedding)
8. [Boundary Detection](#8-boundary-detection)
9. [Consensus](#9-consensus)
10. [Narration](#10-narration)
11. [Prompt Builder](#11-prompt-builder)
12. [Cost Computation](#12-cost-computation)

---

## 1. Architecture Overview

### End-to-End Data Flow

```
Episode (parquet + video)
    │
    ▼
[proprioception.py] extract_proprioception()
    │  → ProprioceptionResult (events, phases, changepoints)
    │
    ▼
[frame_sampler.py] build_description_grid()
    │  → list[FrameSample] (dense near transitions, sparse elsewhere)
    │
    ├──→ [prompt_builder.py] build_{gemini,claude,gpt4o}_prompt()
    │       → (system_prompt, user_preamble)
    │
    ▼
[pipeline.py] _run_single_adapter() × 3 (concurrent)
    │  → per VLM: AdapterResult with list[FrameAnnotation]
    │
    ▼
[embedding.py] embed_descriptions() + compute_similarity_curve()
    │  → per VLM: cosine similarity curves (N-1,)
    │
    ▼
[boundary.py] detect_boundaries_with_debug()
    │  → PELT on similarity → group → score → tier → deduplicate
    │  → list[BoundaryCandidate] with confidence/tier
    │
    ├──→ [consensus.py] compute_consensus_scores()
    │       → per-frame agreement, disagreement regions, QC flag
    │
    ▼
[narration.py] narrate_segments()
    │  → segments with best-model narration, majority-vote labels
    │
    ▼
[pipeline.py] creates Annotation(status="draft", source="ai_ensemble")
```

**Key design decisions:**
- Pipeline is **idempotent**: on retry, completed adapter results are skipped
- All 3 adapters must succeed — **partial 2/3 results fail the run**
- Best-model selection for narration — no LLM synthesis pass
- Requires >= 3 VLM adapters (Gemini, Claude, GPT-4o)

---

## 2. Schemas

**File:** `api/ensemble/schemas.py`

### ProprioceptionEvent (dataclass)
```
frame_index: int, seconds: float, event_type: str, arm: str, details: dict
```
- `event_type`: `"gripper_close"`, `"gripper_open"`, `"velocity_zero"`, `"velocity_onset"`, `"return_home"`
- `arm`: `"left"`, `"right"`, `"single"`
- `details`: Gripper → `{force_before, force_after}`, Velocity → `{speed_rad_s}`, Return → `{position_diff_rad}`

### MotionPhase (dataclass)
```
name: str, start_frame: int, end_frame: int, start_seconds: float, end_seconds: float, description: str
```
- `name`: `"approach"`, `"active_manipulation"`, `"retract"`, `"idle"`

### ProprioceptionResult (dataclass)
```
events, motion_phases, frame_count, is_bimanual, fps, joint_positions?: ndarray, changepoints?: list[int]
```
- `joint_positions`: Shape `(N, 6)` single or `(N, 12)` bimanual (gripper-stripped)
- `changepoints`: Deduplicated, sorted union of all PELT changepoints

### ArmConfig (dataclass)
```
arms: list[str], is_bimanual: bool
```
Factory: `from_proprioception(proprio)` → `["left", "right"]` if bimanual, else `["single"]`

### FrameAnnotation (dataclass)
```
frame_index: int, action: str, objects: list[str], description: str, arm_actions: dict[str, str]
```
- `action`: vocabulary label or `"other"`
- `description`: free text for embedding
- `arm_actions`: e.g. `{"left": "hold_roll", "right": "tear_towel"}`

### AdapterResult (dataclass)
```
adapter_name, annotations: list[FrameAnnotation], input_tokens, output_tokens, cost_usd, model_id, raw_response
```

### FrameSample (dataclass)
```
frame_index: int, seconds: float, trigger: str
```
- `trigger`: `"transition_zone"`, `"sparse"`, `"gripper_event"`, `"velocity_event"`

### PipelineConfig (Pydantic BaseModel)

**PELT parameters:**
| Parameter | Default | Purpose |
|---|---|---|
| `use_crops` | `True` | CROPS penalty auto-selection vs fixed |
| `pelt_speed_penalty_range` | `(1.0, 20.0)` | Speed PELT sweep range |
| `pelt_speed_min_size` | `25` | Min segment ~0.5s at 50fps |
| `pelt_cost_model_speed` | `"l2"` | Ruptures cost model |
| `speed_smoothing_window` | `15` | Rolling mean window |
| `pelt_gripper_penalty_range` | `(0.5, 10.0)` | Gripper PELT sweep range |
| `pelt_gripper_min_size` | `10` | Min segment ~0.2s at 50fps |
| `pelt_cost_model_gripper` | `"l2"` | Cost model |
| `speed_event_min_delta` | `0.05` | Min speed change for event |
| `gripper_event_min_delta` | `0.05` | Min gripper change for event |

**Similarity PELT parameters:**
| Parameter | Default | Purpose |
|---|---|---|
| `pelt_similarity_penalty` | `0.01` | Fixed fallback penalty |
| `pelt_similarity_penalty_range` | `(0.001, 1.0)` | CROPS sweep range |
| `pelt_similarity_min_size` | `2` | Min 2 grid points ~1s at 2Hz |
| `pelt_cost_model_similarity` | `"rbf"` | RBF kernel cost model |
| `crops_n_steps` | `20` | Penalty values in sweep |

**Grid parameters:**
| Parameter | Default | Purpose |
|---|---|---|
| `transition_zone_seconds` | `1.0` | Radius around changepoints |
| `dense_grid_hz` | `2.0` | Dense sampling rate |
| `sparse_grid_hz` | `1.0` | Sparse sampling rate |

**Boundary parameters:**
| Parameter | Default | Purpose |
|---|---|---|
| `alignment_window` | `2` | Grid points for grouping |
| `min_segment_frames` | `15` | Min segment ~0.5s at 30fps |
| `tight_alignment_window` | `2` | Deduplication window |
| `confidence_weights` | `{agreement: 0.50, tightness: 0.20, signal: 0.30}` | Composite scoring |
| `contradiction_penalty` | `0.15` | Penalty for contradictions |

**Tier thresholds:**
| Threshold | Default |
|---|---|
| `confirmed_min_confidence` | `0.70` |
| `likely_min_confidence` | `0.50` |
| `candidate_min_confidence_multi` | `0.30` |
| `candidate_min_confidence_single` | `0.40` |

**Other:**
| Parameter | Default | Purpose |
|---|---|---|
| `embedding_model` | `"all-mpnet-base-v2"` | Sentence-transformer |
| `claude_visual_context_frames` | `5` | Extra frames for Claude |
| `max_descriptions_per_request` | `300` | Per-VLM cap |
| `max_proprio_events` | `30` | Cap in VLM prompt |

### BoundaryCandidate (dataclass)
```
frame_index, confidence: float, tier: str, cost_reduction, frame_spread,
voters: list[str], voter_count, contradiction: bool, contradicting_vlms: list[str]
```
- `tier`: `"confirmed"`, `"likely"`, `"candidate"`, `"weak"`

---

## 3. Broker & Tasks

**File:** `api/ensemble/broker.py`

- Redis-backed Taskiq broker: `ListQueueBroker(REDIS_URL)` with `RedisAsyncResultBackend(result_ex_time=86400)` (24h TTL)
- Initialized with FastAPI: `taskiq_fastapi.init(broker, "api.main:app")`

**File:** `api/ensemble/tasks.py`

### `process_episode_task(episode_id, run_id) -> dict`
Single episode processing. Calls `run_ensemble_pipeline()`. On failure: marks EnsembleRun as failed, re-raises.

### `process_batch_task(episode_ids, triggered_by?, config_override?) -> dict`
Creates `EnsembleRun` per episode, dispatches `process_episode_task.kiq()` for each. Returns `{dispatched, run_ids}`.

---

## 4. Pipeline Orchestrator

**File:** `api/ensemble/pipeline.py`

### `run_ensemble_pipeline(episode_id, run_id, db_session) -> None`

**Step 1 — Setup:** Load run, set `status="running"`, check for completed adapters (idempotency).

**Step 2 — Load episode:** Extract `frame_count`, `duration_secs`, compute fps. Load task context + vocabulary labels.

**Step 3 — Proprioception:** `extract_proprioception(parquet_path, fps, config)` → `proprio`. Build `arm_config`, `description_grid`, `events_text`, `summary_text`.

**Step 4 — Run VLM adapters concurrently:** `asyncio.gather()` over `_run_single_adapter()` for each non-completed adapter. Each adapter result is immediately persisted to `run.adapter_results` JSONB for idempotency.

**Step 5 — Fail on any adapter error.**

**Step 6 — Load all adapter annotations** from JSONB back to `FrameAnnotation` objects.

**Step 7 — Boundary detection:** `detect_boundaries_with_debug()`.

**Step 8 — Consensus:** `compute_consensus_scores()`.

**Step 9 — Narration:** `narrate_segments()`.

**Step 10 — Create draft Annotation** with `source="ai_ensemble"`, full metadata.

**Step 11 — Finalize:** Sum costs, set `status="completed"`.

### `_load_task_context(episode, db_session)`
Traverses `Episode → TaskCollection → Task → TaskVocabulary → Vocabulary`. Returns `(task_context, vocabulary_labels, vocabulary_id)`.

---

## 5. Proprioception Extraction

**File:** `api/ensemble/proprioception.py`

### `extract_proprioception(parquet_path, fps=30.0, config=None) -> ProprioceptionResult`

1. **Read parquet**: Extracts `observation.state` → numpy `(N, D)`
2. **Detect dimensionality**: `D==14` → bimanual, `D==7` → single
3. **Per-arm processing:**
   - Split into 6 joints + 1 gripper per arm
   - Compute joint speed (L2 norm of velocity), optional smoothing
   - PELT on speed signal → classify speed changepoints (`velocity_zero`, `velocity_onset`)
   - PELT on gripper signal → classify gripper changepoints (`gripper_close`, `gripper_open`)
   - Detect return-to-home (heuristic: final 10%, speed < threshold, position near start)
4. **Merge changepoints** from all arms/signals, deduplicate, sort
5. **Compute motion phases**: Classify per-frame as approach/active_manipulation/retract/idle based on max joint speed thresholds (0.3 active, 0.05 moderate)
6. **Extract joint positions** (gripper-stripped)

### PELT Integration

Uses `ruptures.Pelt`. Two modes:
- **CROPS** (default): Sweeps penalty range, normalizes curve, finds elbow via 2nd derivative
- **Fixed**: Uses midpoint of penalty range

### Speed Event Classification
At each changepoint: computes mean speed before/after. Delta > `min_delta` → `velocity_onset`. Delta < `-min_delta` → `velocity_zero`.

### Gripper Event Classification
Same pattern. Delta > 0 → `gripper_open`. Delta < 0 → `gripper_close`.

---

## 6. Frame Sampler

**File:** `api/ensemble/frame_sampler.py`

### `build_description_grid(proprio_result, config) -> list[FrameSample]`

**Builds the common grid shared by ALL VLMs:**
1. Identify transition zones around each PELT changepoint (radius = `transition_zone_seconds * fps`)
2. Walk frames: dense interval (`fps / dense_grid_hz`) in transition zones, sparse interval (`fps / sparse_grid_hz`) elsewhere
3. Add proprioception event frames with priority system: `gripper_event (4) > velocity_event (3) > transition_zone (2) > sparse (1)`
4. Always include first + last frame
5. Sort by frame index

### Per-Adapter Visual Input

- **Gemini**: Gets full video + describes at grid timestamps
- **Claude**: Grid frames + `±5` context frames around events (for visual context only)
- **GPT-4o**: Grid frames as low-detail images

### `format_proprio_events(events, config) -> str`

Formats events for VLM prompts. Caps at `max_proprio_events` (30). When capping: keeps all gripper/return events, ranks velocity events by temporal gap (largest gap = most significant). Appends omission note.

### `select_penalty_crops(signal, min_pen, max_pen, min_size, cost_model, n_steps, fallback_penalty) -> tuple[float, list[int]]`

CROPS elbow detection: sweep penalties, normalize curve, find max 2nd derivative → optimal penalty.

---

## 7. Embedding

**File:** `api/ensemble/embedding.py`

### `embed_descriptions(descriptions: list[str]) -> np.ndarray`

Uses `SentenceTransformer("all-mpnet-base-v2")` (lazy singleton). Returns `(N, 768)` L2-normalized embeddings.

### `compute_similarity_curve(embeddings: ndarray) -> ndarray`

Consecutive cosine similarity: `dot(emb[i], emb[i+1])`. Returns `(N-1,)`.

---

## 8. Boundary Detection

**File:** `api/ensemble/boundary.py`

### `detect_boundaries_with_debug(per_vlm_annotations, config) -> tuple[list[dict], dict]`

**Step 1 — Per-VLM similarity PELT:**
For each VLM: embed descriptions → similarity curve → PELT changepoints (with cost_reduction).

**Step 2 — Map to original frame indices:**
Convert grid-space changepoints back to episode frame indices.

**Step 3 — Temporal proximity grouping:**
Greedy: sort by grid_pos, absorb within `alignment_window`. Each VLM votes at most once per group (keeps highest cost_reduction).

**Step 4 — Contradiction detection:**
Non-voter VLM contradicts if it placed a changepoint in a nearby but different group (within `2 * alignment_window`).

**Step 5 — Composite confidence scoring:**
```
confidence = clamp(
    0.50 * (voter_count / total_vlms)
  + 0.20 * tightness_score
  + 0.30 * signal_score
  - 0.15 * has_contradiction
, 0.0, 1.0)
```

- **Tightness:** `1.0 - frame_spread / alignment_window` (multi-voter), `0.5` (single)
- **Signal:** `min(group_max_cost / global_max_cost, 1.0)`

**Step 6 — Tier assignment:**
| Tier | Requirements |
|---|---|
| `confirmed` | confidence >= 0.70 AND all VLMs voted |
| `likely` | confidence >= 0.50 AND voter_count >= ceil(2/3 * total) |
| `candidate` (multi) | voter_count >= 2 AND confidence >= 0.30 |
| `candidate` (single) | voter_count == 1 AND confidence >= 0.40 |
| `weak` | Everything else |

**Step 7 — Deduplication:**
Greedy merge of boundaries within `tight_alignment_window * avg_spacing` frames, keeping higher confidence.

---

## 9. Consensus

**File:** `api/ensemble/consensus.py`

### `compute_consensus_scores(per_vlm_annotations, config) -> dict`

**Returns:**
```python
{
    "per_frame": [{frame_index, agreement, vlm_count}],
    "disagreement_regions": [{start_frame, end_frame, mean_agreement}],
    "overall_agreement": float,
    "low_consensus_pct": float,
    "needs_qc_flag": bool
}
```

**Per-frame agreement:** For each frame with >= 2 VLM descriptions:
1. Batch embed all descriptions
2. Build per-frame embedding matrix
3. Compute cosine similarity matrix (embeddings are L2-normalized, so `S = E @ E.T`)
4. Agreement = mean of upper-triangle pairwise similarities

**Constants:**
| Constant | Value |
|---|---|
| Consensus threshold | 0.6 |
| Gap merge frames | 5 |
| QC flag threshold | 20% low-consensus |

---

## 10. Narration

**File:** `api/ensemble/narration.py`

### `narrate_segments(boundaries, per_vlm_annotations, vocabulary_labels, total_frames, episode_fps, arm_config) -> list[dict]`

**Per segment:**
1. **Best narration selection:** Among VLMs that voted for bounding boundaries, pick highest `cost_reduction` voter. Select annotation closest to segment midpoint. Fallback: VLM with most annotations in segment.
2. **Majority vote label:** Count all action labels across all VLM annotations in segment. Most common wins. If `"other"` wins, try most common non-"other".
3. **Per-arm labels** (bimanual): Same majority vote using `arm_actions` dict.
4. **Review flag:** If either bounding boundary tier is `"candidate"` or `"weak"`.

**Segment dict:**
```python
{
    "start_frame", "end_frame", "start_seconds", "end_seconds",
    "suggested_label", "label_confidence", "narration", "narrator_vlm",
    "boundary_confidence", "boundary_tier_start", "boundary_tier_end",
    "needs_review", "per_vlm_labels", "arm_actions"
}
```

---

## 11. Prompt Builder

**File:** `api/ensemble/prompt_builder.py`

### Per-Adapter Prompt Differences

| Aspect | Gemini | Claude | GPT-4o |
|---|---|---|---|
| System focus | "Describe ONLY what is visible" | "Focus on describing precisely" | "from multiple camera angles" |
| Long episode (>120s) | Two-step: phases then frames | Same as short | Two-step: phases then frames |
| Cameras | Full video (all cameras) | 1 third-person camera | Up to 2 cameras |
| Visual input | Full video upload | Grid + context frames as images | Grid frames as low-detail images |

### Camera Selection

- **`detect_camera_roles()`**: Heuristic mapping from names to roles (wrist, overhead, etc.)
- **`select_cameras_for_claude()`**: Prefers third-person/overhead, max 1
- **`select_cameras_for_gpt4o()`**: Same priority, max 2

### Common Prompt Elements

All prompts include:
- `TASK:` description
- `OBJECTS IN SCENE:` list
- `ACTION VOCABULARY:` labels
- `ROBOT: Bimanual` line (if applicable)
- Proprioceptive events block
- Motion summary block

---

## 12. Cost Computation

**File:** `api/ensemble/cost.py`

### Canonical Model IDs
| Constant | Value |
|---|---|
| `CLAUDE_MODEL_ID` | `"claude-sonnet-4-5-20250929"` |
| `GEMINI_MODEL_ID` | `"gemini-2.5-pro"` |
| `GPT4O_MODEL_ID` | `"gpt-4o-mini"` |

### Pricing (early 2026)
| Model Prefix | Input $/1M tokens | Output $/1M tokens |
|---|---|---|
| `gemini-2.5-pro` | $1.25 | $10.00 |
| `claude-sonnet-4-5` | $3.00 | $15.00 |
| `gpt-4o-mini` | $0.15 | $0.60 |

### `compute_cost(model_id, input_tokens, output_tokens) -> float`
```
cost = (input_tokens / 1M) * input_rate + (output_tokens / 1M) * output_rate
```

Prefix-matched so dated snapshots resolve correctly. Returns 0.0 with warning if unmatched.
