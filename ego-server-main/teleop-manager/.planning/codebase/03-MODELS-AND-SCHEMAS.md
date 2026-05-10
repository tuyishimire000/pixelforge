# Models & Schemas — Complete Data Layer Documentation

**Generated:** 2026-02-21
**Purpose:** Exhaustive documentation of all database models, Pydantic schemas, enums, constraints, and foreign keys for LLM context during code restructuring.

---

## Table of Contents

1. [Base and Conventions](#1-base-and-conventions)
2. [User & Session Models](#2-user--session)
3. [Station & StationEvent Models](#3-station--stationevent)
4. [Task & Model Models](#4-task--model)
5. [Collection Models](#5-collection-models)
6. [Episode Model](#6-episode)
7. [Trial Model](#7-trial)
8. [Upload & QcResult Models](#8-upload--qcresult)
9. [QcAssignment Model](#9-qcassignment)
10. [Invitation & PasswordReset Models](#10-invitation--passwordreset)
11. [OperatorShift Model](#11-operatorshift)
12. [SavedRobotConfig Model](#12-savedrobotconfig)
13. [CameraModule Model](#13-cameramodule)
14. [TaskDataset Model](#14-taskdataset)
15. [EnsembleRun Model](#15-ensemblerun)
16. [ConfigChange Model](#16-configchange)
17. [Annotation Model](#17-annotation)
18. [AnnotationAssignment Model](#18-annotationassignment)
19. [Vocabulary & TaskVocabulary Models](#19-vocabulary--taskvocabulary)
20. [Pydantic Schemas](#20-pydantic-schemas)
21. [Robot Config & Eval Criteria Schemas](#21-robot-config--eval-criteria)
22. [Complete Enum Summary](#22-enum-summary)
23. [Foreign Key Map](#23-foreign-key-map)
24. [Unique & Partial Index Summary](#24-indexes)

---

## 1. Base and Conventions

**File:** `api/models/__init__.py`

- `Base = DeclarativeBase`
- All PKs: `String(36)`, default `lambda: str(uuid.uuid4())`
- All DB enums use `create_constraint=False` (enforced at app layer only)
- All `updated_at` columns use `onupdate=func.now()` unless noted otherwise

---

## 2. User & Session

**File:** `api/models/user.py`

### User (table: `users`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `email` | String(255) | NO | — | UNIQUE, INDEX |
| `display_name` | String(255) | NO | — | — |
| `password_hash` | Text | NO | — | — |
| `role` | Enum(`manager,operator,admin,annotator`) | NO | `"operator"` | — |
| `is_active` | Boolean | — | `True` | — |
| `approval_status` | Enum(`pending,approved,rejected`) | NO | `"approved"` | server_default `"approved"` |
| `certifications` | JSONB | YES | — | — |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |
| `updated_at` | DateTime(tz) | — | — | server_default `func.now()`, onupdate |

### Session (table: `sessions`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `user_id` | String(36) | NO | — | FK→users.id |
| `refresh_token` | String(255) | NO | — | UNIQUE |
| `expires_at` | DateTime(tz) | NO | — | — |

---

## 3. Station & StationEvent

**File:** `api/models/station.py`

### Station (table: `stations`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `name` | String(255) | NO | — | — |
| `description` | Text | YES | — | — |
| `station_type` | Enum(`single_arm,bimanual,teleop`) | NO | `"single_arm"` | — |
| `hardware_config` | JSONB | YES | — | — |
| `gpu_info` | JSONB | YES | — | — |
| `status` | Enum(`offline,idle,active,recording,error`) | NO | `"offline"` | — |
| `approval_status` | Enum(`pending,approved,rejected`) | NO | `"pending"` | server_default `"pending"` |
| `last_heartbeat` | DateTime(tz) | YES | — | — |
| `current_operator_id` | String(36) | YES | — | FK→users.id |
| `ip_address` | String(45) | YES | — | IPv6-capable |
| `public_key_ed25519` | Text | YES | — | — |
| `hardware_fingerprint` | Text | YES | — | — |
| `registered_at` | DateTime(tz) | YES | — | — |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |
| `updated_at` | DateTime(tz) | — | — | onupdate |

### StationEvent (table: `station_events`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `station_id` | String(36) | NO | — | FK→stations.id, INDEX |
| `operator_id` | String(36) | YES | — | FK→users.id |
| `event_type` | String(100) | NO | — | — |
| `payload` | JSONB | YES | — | — |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |

---

## 4. Task & Model

**File:** `api/models/task.py`

### Task (table: `tasks`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `name` | String(255) | NO | — | — |
| `description` | Text | YES | — | — |
| `task_type` | Enum(`data_collection,model_eval,dagger,qc_review`) | NO | `"data_collection"` | — |
| `objects_list` | ARRAY(Text) | YES | — | PostgreSQL array |
| `expected_action_sequence` | ARRAY(Text) | YES | — | PostgreSQL array |
| `setup_notes` | Text | YES | — | — |
| `robot_config` | JSONB | YES | — | — |
| `model_id` | String(36) | YES | — | FK→models.id |
| `qc_config` | JSONB | YES | — | — |
| `eval_criteria` | JSONB | YES | — | — |
| `intervention_conditions` | JSONB | YES | — | — |
| `created_by` | String(36) | YES | — | FK→users.id |
| `is_archived` | Boolean | NO | — | server_default `"false"` |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |
| `updated_at` | DateTime(tz) | — | — | onupdate |

### Model (table: `models`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `name` | String(255) | NO | — | — |
| `version` | String(100) | YES | — | — |
| `description` | Text | YES | — | — |
| `checkpoint_path` | Text | YES | — | — |
| `model_type` | Enum(`openpi,xvla,smolvla`) | NO | — | — |
| `checkpoint_source` | String(20) | NO | — | server_default `"minio"` |
| `hf_repo_id` | String(255) | YES | — | — |
| `hf_revision` | String(255) | YES | — | — |
| `checkpoint_sha256` | String(64) | YES | — | — |
| `checkpoint_size_bytes` | BigInteger | YES | — | — |
| `config` | JSONB | YES | — | — |
| `min_vram_mb` | Integer | YES | — | — |
| `tags` | ARRAY(Text) | YES | — | — |
| `input_shape` | JSONB | YES | — | — |
| `output_shape` | JSONB | YES | — | — |
| `is_active` | Boolean | NO | — | server_default `"true"` |
| `created_by` | String(36) | YES | — | FK→users.id |
| `created_at` / `updated_at` | DateTime(tz) | — | — | standard |

---

## 5. Collection Models

### TaskCollection (table: `task_collections`)

**File:** `api/models/collection.py`

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `task_id` | String(36) | NO | — | FK→tasks.id, INDEX |
| `name` | String(255) | YES | — | — |
| `status` | Enum(`draft,assigned,in_progress,paused,completed,cancelled`) | NO | `"draft"` | — |
| `target_episodes` | Integer | — | `0` | — |
| `completed_episodes` | Integer | — | `0` | — |
| `assigned_operator_id` | String(36) | YES | — | FK→users.id (legacy) |
| `assigned_station_id` | String(36) | YES | — | FK→stations.id |
| `dataset_name` | String(255) | YES | — | — |
| `priority` | Integer | — | `0` | — |
| `is_archived` | Boolean | NO | — | server_default `"false"` |
| `target_trials` | Integer | YES | — | — |
| `completed_trials` | Integer | YES | — | — |
| `due_date` | Date | YES | — | — |
| `created_at` / `updated_at` | DateTime(tz) | — | — | standard |

### CollectionOperator (table: `collection_operators`)

**File:** `api/models/collection_operator.py`

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `collection_id` | String(36) | NO | — | FK→task_collections.id (CASCADE), INDEX |
| `operator_id` | String(36) | NO | — | FK→users.id (CASCADE), INDEX |
| `assigned_at` | DateTime(tz) | — | — | server_default `func.now()` |

**Unique constraint:** `(collection_id, operator_id)` named `uq_collection_operator`

---

## 6. Episode

**File:** `api/models/episode.py` (table: `episodes`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `collection_id` | String(36) | NO | — | FK→task_collections.id, INDEX |
| `station_id` | String(36) | YES | — | FK→stations.id |
| `operator_id` | String(36) | YES | — | FK→users.id |
| `episode_index` | Integer | — | `0` | — |
| `status` | Enum(`recording,finalizing,completed,discarded,flagged`) | NO | `"recording"` | — |
| `frame_count` | Integer | — | `0` | — |
| `duration_secs` | Float | — | `0.0` | — |
| `task_description` | Text | YES | — | — |
| `dataset_path` | Text | YES | — | — |
| `parquet_path` | Text | YES | — | — |
| `video_paths` | JSONB | YES | — | — |
| `quality_score` | Float | YES | — | — |
| `review_notes` | Text | YES | — | — |
| `created_at` / `updated_at` | DateTime(tz) | — | — | standard |

**Partial unique index:** `(collection_id, episode_index, station_id)` WHERE `status != 'discarded'` — enables gap-filling after deletion.

---

## 7. Trial

**File:** `api/models/trial.py` (table: `trials`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `collection_id` | String(36) | YES | — | FK→task_collections.id |
| `episode_id` | String(36) | YES | — | FK→episodes.id |
| `station_id` | String(36) | YES | — | FK→stations.id |
| `operator_id` | String(36) | YES | — | FK→users.id |
| `model_id` | String(36) | YES | — | FK→models.id |
| `trial_index` | Integer | — | `0` | — |
| `result` | Enum(`success,failure,partial,error`) | YES | — | — |
| `duration_secs` | Float | YES | — | — |
| `metrics` | JSONB | YES | — | — |
| `intervention_count` | Integer | YES | — | — |
| `intervention_events` | JSONB | YES | — | — |
| `progress` | Float | YES | — | — |
| `notes` | Text | YES | — | — |
| `created_at` / `updated_at` | DateTime(tz) | — | — | standard |

---

## 8. Upload & QcResult

**File:** `api/models/upload.py`

### DatasetUpload (table: `dataset_uploads`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `episode_id` | String(36) | NO | — | FK→episodes.id, INDEX |
| `station_id` | String(36) | YES | — | FK→stations.id |
| `local_directory` | Text | YES | — | — |
| `s3_bucket` | Text | YES | — | — |
| `s3_prefix` | Text | YES | — | — |
| `status` | Enum(`pending,uploading,completed,failed,verified`) | NO | `"pending"` | — |
| `total_bytes` | BigInteger | YES | — | — |
| `transferred_bytes` | BigInteger | YES | — | — |
| `transfer_speed_bps` | BigInteger | YES | — | — |
| `manifest` | JSONB | YES | — | — |
| `attempt_count` | Integer | — | `0` | — |
| `last_attempt_at` | DateTime(tz) | YES | — | — |
| `last_progress_at` | DateTime(tz) | YES | — | — |
| `idempotency_key` | Text | YES | — | UNIQUE |
| `error_message` | Text | YES | — | — |
| `started_at` | DateTime(tz) | YES | — | — |
| `completed_at` | DateTime(tz) | YES | — | — |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |

### QcResult (table: `qc_results`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `episode_id` | String(36) | NO | — | FK→episodes.id, INDEX |
| `status` | Enum(`pending,needs_review,flagged,rejected,approved,discarded`) | NO | `"pending"` | — |
| `manifest_verified` | Boolean | YES | — | — |
| `hz_variance` | Float | YES | — | — |
| `dropped_frames` | Integer | YES | — | — |
| `alignment_score` | Float | YES | — | — |
| `frozen_frame_count` | Integer | YES | — | — |
| `mean_jerk` | Float | YES | — | — |
| `max_jerk` | Float | YES | — | — |
| `mean_action_norm` | Float | YES | — | — |
| `max_action_norm` | Float | YES | — | — |
| `idle_frame_count` | Integer | YES | — | — |
| `duration_zscore` | Float | YES | — | — |
| `start_state` | JSONB | YES | — | — |
| `end_state` | JSONB | YES | — | — |
| `video_frame_aligned` | Boolean | YES | — | — |
| `video_frame_count` | Integer | YES | — | — |
| `parquet_frame_count` | Integer | YES | — | — |
| `proxy_video_key` | Text | YES | — | — |
| `reviewer_id` | String(36) | YES | — | FK→users.id |
| `notes` | Text | YES | — | — |
| `auto_checked_at` | DateTime(tz) | YES | — | — |
| `reviewed_at` | DateTime(tz) | YES | — | — |
| `created_at` / `updated_at` | DateTime(tz) | — | — | standard |

---

## 9. QcAssignment

**File:** `api/models/qc_assignment.py` (table: `qc_assignments`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `collection_id` | String(36) | NO | — | FK→task_collections.id, INDEX |
| `qc_result_id` | String(36) | NO | — | FK→qc_results.id, UNIQUE |
| `reviewer_id` | String(36) | NO | — | FK→users.id, INDEX |
| `status` | Enum(`pending,reviewed`) | NO | `"pending"` | — |
| `assigned_at` | DateTime(tz) | — | — | server_default `func.now()` |
| `reviewed_at` | DateTime(tz) | YES | — | — |

---

## 10. Invitation & PasswordReset

### Invitation (table: `invitations`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `email` | String(255) | NO | — | INDEX |
| `role` | String(50) | NO | — | — |
| `token` | String(255) | NO | `secrets.token_urlsafe(32)` | UNIQUE, INDEX |
| `invited_by` | String(36) | NO | — | FK→users.id |
| `expires_at` | DateTime(tz) | NO | `now + invite_token_expire_hours` | Dynamic |
| `accepted_at` | DateTime(tz) | YES | — | — |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |

### PasswordReset (table: `password_resets`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `user_id` | String(36) | NO | — | FK→users.id |
| `token` | String(255) | NO | `secrets.token_urlsafe(32)` | UNIQUE, INDEX |
| `expires_at` | DateTime(tz) | NO | `now + reset_token_expire_hours` | Dynamic |
| `used_at` | DateTime(tz) | YES | — | — |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |

---

## 11. OperatorShift

**File:** `api/models/shift.py` (table: `operator_shifts`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `operator_id` | String(36) | NO | — | FK→users.id, INDEX |
| `clock_in` | DateTime(tz) | NO | — | server_default `func.now()` |
| `clock_out` | DateTime(tz) | YES | — | — |
| `duration_secs` | Numeric | YES | — | Arbitrary precision |
| `notes` | Text | YES | — | — |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |

---

## 12. SavedRobotConfig

**File:** `api/models/saved_robot_config.py` (table: `saved_robot_configs`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `name` | String(255) | NO | — | UNIQUE |
| `description` | Text | YES | — | — |
| `config` | JSONB | NO | — | — |
| `created_by` | String(36) | YES | — | FK→users.id |
| `is_active` | Boolean | NO | — | server_default `"true"` |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |
| `updated_at` | DateTime(tz) | YES | — | **No onupdate** — manual |

---

## 13. CameraModule

**File:** `api/models/camera_module.py` (table: `camera_modules`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `slug` | String(100) | NO | — | UNIQUE, INDEX |
| `name` | String(255) | NO | — | — |
| `manufacturer` | String(255) | NO | — | — |
| `camera_type` | String(50) | NO | — | — |
| `default_width` | Integer | NO | — | — |
| `default_height` | Integer | NO | — | — |
| `default_fps` | Integer | NO | — | — |
| `default_jpeg_quality` | Integer | NO | — | server_default `"85"` |
| `max_width` | Integer | YES | — | — |
| `max_height` | Integer | YES | — | — |
| `max_fps` | Integer | YES | — | — |
| `description` | Text | YES | — | — |
| `is_active` | Boolean | NO | — | server_default `"true"` |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |

---

## 14. TaskDataset

**File:** `api/models/task_dataset.py` (table: `task_datasets`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `task_id` | String(36) | NO | — | FK→tasks.id, INDEX |
| `s3_bucket` | Text | YES | — | — |
| `s3_prefix` | Text | YES | — | — |
| `status` | String(20) | NO | `"building"` | Not Enum |
| `total_episodes` | Integer | — | `0` | — |
| `total_frames` | Integer | — | `0` | — |
| `total_duration_secs` | Float | — | `0.0` | — |
| `total_bytes` | BigInteger | YES | — | — |
| `source_collection_ids` | JSONB | NO | `list` | — |
| `qc_filter_used` | String(50) | YES | — | — |
| `skipped_episodes` | Integer | — | `0` | — |
| `progress` | Float | — | `0.0` | — |
| `error_message` | Text | YES | — | — |
| `created_at` / `updated_at` | DateTime(tz) | — | — | standard |
| `completed_at` | DateTime(tz) | YES | — | — |

Status lifecycle: `building → ready | failed` (or `queued → building → ready | failed`)

---

## 15. EnsembleRun

**File:** `api/models/ensemble_run.py` (table: `ensemble_runs`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `episode_id` | String(36) | NO | — | FK→episodes.id, INDEX |
| `status` | String(20) | NO | `"pending"` | INDEX (named `ix_ensemble_runs_status`) |
| `adapter_results` | JSONB | YES | — | `{name: {status, annotations, cost, tokens, model_id}}` |
| `boundaries` | JSONB | YES | — | `[{frame_index, confidence, tier, ...}]` |
| `agreement_scores` | JSONB | YES | — | `{per_frame, overall, low_consensus_pct, needs_qc_flag}` |
| `segments` | JSONB | YES | — | `[{start_frame, end_frame, label, narration, ...}]` |
| `total_cost` | Float | YES | — | — |
| `config` | JSONB | YES | — | PipelineConfig snapshot |
| `error_message` | Text | YES | — | — |
| `retry_count` | Integer | — | `0` | — |
| `triggered_by` | String(36) | YES | — | FK→users.id |
| `started_at` | DateTime(tz) | YES | — | — |
| `completed_at` | DateTime(tz) | YES | — | — |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |

---

## 16. ConfigChange

**File:** `api/models/config_change.py` (table: `config_changes`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `entity_type` | String(50) | NO | — | Polymorphic: `"task"` or `"station"` |
| `entity_id` | String(36) | NO | — | INDEX (not FK) |
| `changed_by` | String(36) | YES | — | FK→users.id |
| `previous_config` | JSONB | YES | — | — |
| `new_config` | JSONB | YES | — | — |
| `change_summary` | Text | YES | — | — |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |

---

## 17. Annotation

**File:** `api/models/annotation.py` (table: `annotations`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `episode_id` | String(36) | NO | — | FK→episodes.id, INDEX |
| `vocabulary_id` | String(36) | YES | — | FK→vocabularies.id |
| `version` | Integer | NO | `1` | — |
| `status` | Enum(`draft,submitted,verified,rejected,exported`) | NO | `"draft"` | — |
| `segments` | JSONB | YES | — | — |
| `metadata` | JSONB | YES | — | Column name `"metadata"`, Python attr `metadata_` |
| `source` | String(50) | NO | `"manual"` | — |
| `created_by` | String(36) | YES | — | FK→users.id |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |

**Composite index:** `(episode_id, version)` named `ix_annotations_episode_version`

---

## 18. AnnotationAssignment

**File:** `api/models/annotation_assignment.py` (table: `annotation_assignments`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `episode_id` | String(36) | NO | — | FK→episodes.id, INDEX |
| `task_id` | String(36) | NO | — | FK→tasks.id, INDEX |
| `annotator_id` | String(36) | NO | — | FK→users.id, INDEX |
| `status` | String(50) | NO | `"assigned"` | Not Enum |
| `rejection_notes` | Text | YES | — | — |
| `assigned_at` | DateTime(tz) | — | — | server_default `func.now()` |
| `assigned_by` | String(36) | YES | — | FK→users.id |
| `started_at` | DateTime(tz) | YES | — | — |
| `submitted_at` | DateTime(tz) | YES | — | — |
| `verified_at` | DateTime(tz) | YES | — | — |

**Partial unique index:** `episode_id` WHERE `status NOT IN ('verified', 'rejected')` — at most one active assignment per episode.

---

## 19. Vocabulary & TaskVocabulary

**File:** `api/models/vocabulary.py`

### Vocabulary (table: `vocabularies`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `name` | String(255) | NO | — | — |
| `description` | Text | YES | — | — |
| `version` | Integer | NO | `1` | — |
| `labels` | JSONB | YES | — | `[{id, name, group?, color?, description?, order}]` |
| `groups` | JSONB | YES | — | `[{id, name, order}]` |
| `created_by` | String(36) | YES | — | FK→users.id |
| `is_archived` | Boolean | NO | — | server_default `"false"` |
| `created_at` / `updated_at` | DateTime(tz) | — | — | standard |

### TaskVocabulary (table: `task_vocabularies`)

| Column | Type | Null | Default | Constraints |
|---|---|---|---|---|
| `id` | String(36) | NO | uuid4 | PK |
| `task_id` | String(36) | NO | — | FK→tasks.id, INDEX |
| `vocabulary_id` | String(36) | NO | — | FK→vocabularies.id, INDEX |
| `extra_labels` | JSONB | YES | — | — |
| `created_at` | DateTime(tz) | — | — | server_default `func.now()` |

**Unique constraint:** `(task_id, vocabulary_id)` named `uq_task_vocabulary`

---

## 20. Pydantic Schemas

All schemas in `api/schemas/`. Key patterns:
- `*Create` → request body for POST (required fields + defaults)
- `*Update` → request body for PATCH (all optional, `exclude_unset=True`)
- `*Response` → response model with `model_config = {"from_attributes": True}`

### Notable Schema Features

- **`annotation.py`**: `metadata_` field with `alias="metadata"` to avoid SQLAlchemy collision. `AnnotationUpdate` uses `expected_version` for optimistic locking.
- **`task.py`**: Three validators — `robot_config` against `RobotConfig`, `qc_config` against `QcConfig`, `eval_criteria` against `EvalCriteria`.
- **`station.py`**: `StationUpdate.validate_hardware_config` validates dict against `StationHardwareConfig` when `schema_version==1`.
- **`model.py`**: `ModelCreate.validate_checkpoint_location` enforces `checkpoint_path` for minio source, `hf_repo_id` for huggingface source.
- **`saved_robot_config.py`**: Config validated against `RobotConfig` on create/update.
- **`invitation.py`**: Role validated via regex `"^(operator|manager|admin)$"`. Bulk limited to 50 emails.

---

## 21. Robot Config & Eval Criteria

**File:** `api/schemas/robot_config.py`

### Enums
- `RobotType`: `single_arm`, `bimanual`
- `ArmPlatform`: 19 values (hobby: `so100, so101, koch_v1_1, moss_v1`; research entry: `yam, yam_pro, piper, arx_x5, unitree_d1t`; research mid: `viperx300s, widowx250s, xarm5, xarm6, xarm7`; industrial: `franka, ur5e, kinova_gen3, kuka_iiwa`; `custom`)
- `CameraPreset`: `aloha_4cam, bimanual_3cam, single_wrist_top, single_top_only, droid_3cam, single_wrist_only, custom`
- `CameraType`: `generic, usb, realsense`
- `TrainingTarget`: `pi0, pi0_fast, act, diffusion_policy, octo, openvla, openvla_oft, xvla, smolvla, tdmpc, general`
- `ModelTemplate`: `aloha_bimanual, bimanual_standard, single_standard, single_minimal, single_droid`

### RobotConfig
`schema_version: Literal[1]`, `robot_type`, `arm_platform?`, `camera_preset`, `cameras: list[CameraSpec]`, `training_target?`, `model_template?`, `arm_dof?`, `custom_arm_name?`

### StationHardwareConfig
`schema_version: Literal[1]`, `robot_type`, `arm_platform`, `arm_dof: int = 7`, `cameras: list[StationCameraInfo]`, `custom_arm_name?`

### Constants
- `ARM_PLATFORM_INFO`: 19 entries with `label, dof, gripper_type, manufacturer, price_tier`
- `CAMERA_PRESET_SPECS`: 6 presets with expected camera lists
- `MODEL_TEMPLATE_DEFS`: 5 templates with `robot_type, camera_preset, description`

**File:** `api/schemas/eval_criteria.py`

### EvalCriteria
`schema_version: 2`, `conditions: list[EvalCondition]`, `success_rule: "all_required"`, `trial_timeout_secs?`, `notes_required: bool`, `notes_prompt: str`

### EvalCondition
`id, label, type: "binary"|"categorical"|"numeric"`, `required_for_success`, `order, description, options?, min?, max?`

### `derive_trial_result(eval_criteria, condition_responses) -> tuple[str, float]`
Counts required binary conditions with `value==True`. Returns `("success", 1.0)` if all pass, else `("failure", progress)`.

---

## 22. Enum Summary

| Enum | Values | Table.Column |
|---|---|---|
| `user_role` | manager, operator, admin, annotator | users.role |
| `user_approval_status` | pending, approved, rejected | users.approval_status |
| `station_type` | single_arm, bimanual, teleop | stations.station_type |
| `station_status` | offline, idle, active, recording, error | stations.status |
| `approval_status` | pending, approved, rejected | stations.approval_status |
| `task_type` | data_collection, model_eval, dagger, qc_review | tasks.task_type |
| `model_type` | openpi, xvla, smolvla | models.model_type |
| `collection_status` | draft, assigned, in_progress, paused, completed, cancelled | task_collections.status |
| `episode_status` | recording, finalizing, completed, discarded, flagged | episodes.status |
| `trial_result` | success, failure, partial, error | trials.result |
| `upload_status` | pending, uploading, completed, failed, verified | dataset_uploads.status |
| `qc_status` | pending, needs_review, flagged, rejected, approved, discarded | qc_results.status |
| `qc_assignment_status` | pending, reviewed | qc_assignments.status |
| `annotation_status` | draft, submitted, verified, rejected, exported | annotations.status |

---

## 23. Foreign Key Map

| Source | Target | ON DELETE |
|---|---|---|
| sessions.user_id | users.id | — |
| stations.current_operator_id | users.id | — |
| station_events.station_id | stations.id | — |
| station_events.operator_id | users.id | — |
| tasks.model_id | models.id | — |
| tasks.created_by | users.id | — |
| models.created_by | users.id | — |
| task_collections.task_id | tasks.id | — |
| task_collections.assigned_operator_id | users.id | — |
| task_collections.assigned_station_id | stations.id | — |
| collection_operators.collection_id | task_collections.id | CASCADE |
| collection_operators.operator_id | users.id | CASCADE |
| episodes.collection_id | task_collections.id | — |
| episodes.station_id | stations.id | — |
| episodes.operator_id | users.id | — |
| trials.collection_id | task_collections.id | — |
| trials.episode_id | episodes.id | — |
| trials.station_id | stations.id | — |
| trials.operator_id | users.id | — |
| trials.model_id | models.id | — |
| dataset_uploads.episode_id | episodes.id | — |
| dataset_uploads.station_id | stations.id | — |
| qc_results.episode_id | episodes.id | — |
| qc_results.reviewer_id | users.id | — |
| qc_assignments.collection_id | task_collections.id | — |
| qc_assignments.qc_result_id | qc_results.id | — |
| qc_assignments.reviewer_id | users.id | — |
| invitations.invited_by | users.id | — |
| password_resets.user_id | users.id | — |
| operator_shifts.operator_id | users.id | — |
| saved_robot_configs.created_by | users.id | — |
| task_datasets.task_id | tasks.id | — |
| ensemble_runs.episode_id | episodes.id | — |
| ensemble_runs.triggered_by | users.id | — |
| config_changes.changed_by | users.id | — |
| annotations.episode_id | episodes.id | — |
| annotations.vocabulary_id | vocabularies.id | — |
| annotations.created_by | users.id | — |
| annotation_assignments.episode_id | episodes.id | — |
| annotation_assignments.task_id | tasks.id | — |
| annotation_assignments.annotator_id | users.id | — |
| annotation_assignments.assigned_by | users.id | — |
| vocabularies.created_by | users.id | — |
| task_vocabularies.task_id | tasks.id | — |
| task_vocabularies.vocabulary_id | vocabularies.id | — |

---

## 24. Indexes

| Table | Name | Columns | Type | Condition |
|---|---|---|---|---|
| users | (implicit) | email | UNIQUE + INDEX | — |
| sessions | (implicit) | refresh_token | UNIQUE | — |
| collection_operators | uq_collection_operator | (collection_id, operator_id) | UNIQUE | — |
| episodes | uq_episodes_collection_index_station | (collection_id, episode_index, station_id) | PARTIAL UNIQUE | `status != 'discarded'` |
| dataset_uploads | (implicit) | idempotency_key | UNIQUE | — |
| qc_assignments | uq_qc_assignment_result | qc_result_id | UNIQUE | — |
| invitations | (implicit) | token | UNIQUE + INDEX | — |
| password_resets | (implicit) | token | UNIQUE + INDEX | — |
| saved_robot_configs | (implicit) | name | UNIQUE | — |
| camera_modules | (implicit) | slug | UNIQUE + INDEX | — |
| annotations | ix_annotations_episode_version | (episode_id, version) | COMPOSITE INDEX | — |
| annotation_assignments | uq_annotation_assignment_episode_active | episode_id | PARTIAL UNIQUE | `status NOT IN ('verified','rejected')` |
| ensemble_runs | ix_ensemble_runs_status | status | INDEX | — |
| task_vocabularies | uq_task_vocabulary | (task_id, vocabulary_id) | UNIQUE | — |
