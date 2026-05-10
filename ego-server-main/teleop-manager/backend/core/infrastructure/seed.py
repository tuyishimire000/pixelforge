"""Populate DB with test users, stations, and tasks for development.

Idempotent: safe to run multiple times. Uses get_or_create pattern
so existing records are skipped without duplicate key errors.
"""
import asyncio
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import async_session_factory, engine
from core.models import Base
from core.models import (
    CameraModule,
    CollectionOperator,
    Model,
    SavedRobotConfig,
    ShiftAssignment,
    ShiftCollectionLink,
    ShiftTemplate,
    ShiftTemplateEntry,
    Station,
    Task,
    TaskCollection,
    User,
)
from core.domains.user.auth import hash_password


async def get_or_create(
    db: AsyncSession,
    model,
    lookup_field: str,
    lookup_value,
    defaults: dict,
):
    """Return existing record or create new one. Idempotent."""
    stmt = select(model).where(getattr(model, lookup_field) == lookup_value)
    result = await db.execute(stmt)
    existing = result.scalar_one_or_none()
    if existing:
        return existing, False
    obj = model(**{lookup_field: lookup_value, **defaults})
    db.add(obj)
    await db.flush()
    return obj, True


async def seed():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    created_any = False

    async with async_session_factory() as db:
        # ── Users ──────────────────────────────────────────────────────────
        admin, created = await get_or_create(db, User, "email", "admin@teleop.local", {
            "id": str(uuid.uuid4()),
            "display_name": "Admin User",
            "password_hash": hash_password("admin123"),
            "role": "admin",
            "is_active": True,
            "approval_status": "approved",
        })
        created_any = created_any or created

        manager, created = await get_or_create(db, User, "email", "manager@teleop.local", {
            "id": str(uuid.uuid4()),
            "display_name": "Manager User",
            "password_hash": hash_password("manager123"),
            "role": "manager",
            "is_active": True,
            "approval_status": "approved",
        })
        created_any = created_any or created

        operator, created = await get_or_create(db, User, "email", "operator@teleop.local", {
            "id": str(uuid.uuid4()),
            "display_name": "Operator User",
            "password_hash": hash_password("operator123"),
            "role": "operator",
            "is_active": True,
            "approval_status": "approved",
        })
        created_any = created_any or created

        operator2, created = await get_or_create(db, User, "email", "operator2@teleop.local", {
            "id": str(uuid.uuid4()),
            "display_name": "Operator Two",
            "password_hash": hash_password("operator123"),
            "role": "operator",
            "is_active": True,
            "approval_status": "approved",
        })
        created_any = created_any or created

        # ── Stations ───────────────────────────────────────────────────────
        station1, created = await get_or_create(db, Station, "name", "Station-01", {
            "id": str(uuid.uuid4()),
            "station_type": "single_arm",
            "status": "idle",
            "approval_status": "approved",
        })
        created_any = created_any or created

        station2, created = await get_or_create(db, Station, "name", "Station-02", {
            "id": str(uuid.uuid4()),
            "station_type": "bimanual",
            "status": "offline",
            "approval_status": "approved",
        })
        created_any = created_any or created

        # ── Robot configs (reusable) ──────────────────────────────────────
        single_arm_so100_config = {
            "schema_version": 1,
            "robot_type": "single_arm",
            "arm_platform": "so100",
            "camera_preset": "single_wrist_top",
            "cameras": [
                {"name": "wrist", "type": "generic"},
                {"name": "top", "type": "generic"},
            ],
            "training_target": "act",
            "model_template": "single_standard",
        }

        single_arm_xarm7_config = {
            "schema_version": 1,
            "robot_type": "single_arm",
            "arm_platform": "xarm7",
            "camera_preset": "droid_3cam",
            "cameras": [
                {"name": "wrist", "type": "realsense"},
                {"name": "env_left", "type": "realsense"},
                {"name": "env_right", "type": "realsense"},
            ],
            "training_target": "diffusion_policy",
            "model_template": "single_droid",
        }

        bimanual_aloha_config = {
            "schema_version": 1,
            "robot_type": "bimanual",
            "arm_platform": "viperx300s",
            "camera_preset": "aloha_4cam",
            "cameras": [
                {"name": "cam_left_wrist", "type": "generic"},
                {"name": "cam_right_wrist", "type": "generic"},
                {"name": "cam_high", "type": "generic"},
                {"name": "cam_low", "type": "generic"},
            ],
            "training_target": "act",
            "model_template": "aloha_bimanual",
        }

        single_arm_franka_config = {
            "schema_version": 1,
            "robot_type": "single_arm",
            "arm_platform": "franka",
            "camera_preset": "single_wrist_top",
            "cameras": [
                {"name": "wrist", "type": "realsense"},
                {"name": "top", "type": "realsense"},
            ],
            "training_target": "pi0",
            "model_template": "single_standard",
        }

        bimanual_arx_config = {
            "schema_version": 1,
            "robot_type": "bimanual",
            "arm_platform": "arx_x5",
            "camera_preset": "bimanual_3cam",
            "cameras": [
                {"name": "cam_left_wrist", "type": "generic"},
                {"name": "cam_right_wrist", "type": "generic"},
                {"name": "cam_high", "type": "realsense"},
            ],
            "training_target": "pi0",
            "model_template": "bimanual_standard",
        }

        single_arm_ur5e_config = {
            "schema_version": 1,
            "robot_type": "single_arm",
            "arm_platform": "ur5e",
            "camera_preset": "single_top_only",
            "cameras": [
                {"name": "top", "type": "realsense"},
            ],
            "training_target": "octo",
            "model_template": "single_minimal",
        }

        # ── Tasks ──────────────────────────────────────────────────────────
        task1, created = await get_or_create(db, Task, "name", "Pick red cup", {
            "id": str(uuid.uuid4()),
            "description": "Pick up red cup from table and place on tray",
            "task_type": "data_collection",
            "robot_config": single_arm_so100_config,
            "objects_list": ["red cup", "tray"],
            "expected_action_sequence": ["reach", "grasp", "lift", "transport", "place"],
            "setup_notes": "Place red cup upright in center of table. Tray on right side.",
            "created_by": manager.id,
        })
        created_any = created_any or created

        task2, created = await get_or_create(db, Task, "name", "Stack blocks", {
            "id": str(uuid.uuid4()),
            "description": "Stack 3 colored blocks in order (red, green, blue from bottom to top)",
            "task_type": "data_collection",
            "robot_config": single_arm_xarm7_config,
            "objects_list": ["red block", "green block", "blue block"],
            "expected_action_sequence": ["reach red", "grasp", "place center", "reach green", "grasp", "stack", "reach blue", "grasp", "stack"],
            "setup_notes": "Scatter blocks randomly on left half of table. Target zone marked on right.",
            "created_by": manager.id,
        })
        created_any = created_any or created

        task_towel, created = await get_or_create(db, Task, "name", "Tear paper towel", {
            "id": str(uuid.uuid4()),
            "description": "Tear a single sheet off a paper towel roll using bimanual ALOHA robot arms",
            "task_type": "data_collection",
            "robot_config": bimanual_aloha_config,
            "objects_list": ["paper towel roll"],
            "expected_action_sequence": ["stabilize roll", "grip perforation", "tear", "release"],
            "setup_notes": "Mount paper towel roll on holder between both arms.",
            "created_by": manager.id,
        })
        created_any = created_any or created

        task_drawer, created = await get_or_create(db, Task, "name", "Open drawer and retrieve object", {
            "id": str(uuid.uuid4()),
            "description": "Open a drawer, grasp the object inside, and place it on the table",
            "task_type": "data_collection",
            "robot_config": single_arm_franka_config,
            "objects_list": ["drawer", "sponge"],
            "expected_action_sequence": ["reach handle", "grasp", "pull open", "release", "reach object", "grasp", "lift", "place on table"],
            "setup_notes": "Small cabinet with single drawer placed within arm reach. Put sponge inside.",
            "created_by": manager.id,
        })
        created_any = created_any or created

        task_fold, created = await get_or_create(db, Task, "name", "Fold towel in half", {
            "id": str(uuid.uuid4()),
            "description": "Use both arms to fold a hand towel in half on the table",
            "task_type": "data_collection",
            "robot_config": bimanual_arx_config,
            "objects_list": ["hand towel"],
            "expected_action_sequence": ["grip corners", "lift", "bring together", "press fold"],
            "setup_notes": "Lay towel flat and centered between both arms.",
            "created_by": manager.id,
        })
        created_any = created_any or created

        task_sort, created = await get_or_create(db, Task, "name", "Sort objects by color", {
            "id": str(uuid.uuid4()),
            "description": "Sort 6 objects into 2 bins by color (warm colors left, cool colors right)",
            "task_type": "data_collection",
            "robot_config": single_arm_ur5e_config,
            "objects_list": ["red ball", "orange cube", "yellow cylinder", "green ball", "blue cube", "purple cylinder", "left bin", "right bin"],
            "expected_action_sequence": ["identify color", "grasp", "place in correct bin"],
            "setup_notes": "Scatter objects in center. Left bin for warm (red/orange/yellow), right bin for cool (green/blue/purple).",
            "created_by": manager.id,
        })
        created_any = created_any or created

        # ── Models ────────────────────────────────────────────────────────
        model1, created = await get_or_create(db, Model, "name", "OpenPI Pick-Place v0.1", {
            "id": str(uuid.uuid4()),
            "description": "Baseline OpenPI model for pick-and-place evaluation",
            "model_type": "openpi",
            "checkpoint_source": "huggingface",
            "hf_repo_id": "verlet-ai/openpi-pick-place-v0.1",
            "version": "0.1.0",
            "tags": ["pick-place", "baseline"],
            "min_vram_mb": 8000,
            "created_by": manager.id,
        })
        created_any = created_any or created

        model2, created = await get_or_create(db, Model, "name", "SmolVLA Stack-Blocks v0.2", {
            "id": str(uuid.uuid4()),
            "description": "SmolVLA fine-tuned on block stacking",
            "model_type": "smolvla",
            "checkpoint_source": "minio",
            "checkpoint_path": "models/smolvla-stack-blocks-v0.2/checkpoint.safetensors",
            "version": "0.2.0",
            "tags": ["stacking", "smolvla"],
            "min_vram_mb": 4000,
            "created_by": manager.id,
        })
        created_any = created_any or created

        # ── Eval Tasks ────────────────────────────────────────────────────
        eval_task, created = await get_or_create(db, Task, "name", "Eval pick-place policy", {
            "id": str(uuid.uuid4()),
            "description": "Evaluate OpenPI pick-place model on standard pick-and-place task",
            "task_type": "model_eval",
            "robot_config": single_arm_so100_config,
            "model_id": model1.id,
            "eval_criteria": {
                "schema_version": 1,
                "trial_timeout_secs": 120,
                "custom_dimensions": [
                    {
                        "key": "grasp_quality",
                        "name": "Grasp Quality",
                        "description": "How cleanly did the robot grasp the object?",
                    },
                    {
                        "key": "placement_accuracy",
                        "name": "Placement Accuracy",
                        "description": "How close to the target position was the final placement?",
                    },
                ],
            },
            "setup_notes": "Place a red cup in the center of the table. Tray should be to the right.",
            "created_by": manager.id,
        })
        created_any = created_any or created

        eval_stacking, created = await get_or_create(db, Task, "name", "Eval block stacking v0.2", {
            "id": str(uuid.uuid4()),
            "description": "Evaluate SmolVLA block stacking model on 3-block stacking benchmark",
            "task_type": "model_eval",
            "robot_config": single_arm_xarm7_config,
            "model_id": model2.id,
            "eval_criteria": {
                "schema_version": 1,
                "trial_timeout_secs": 180,
                "custom_dimensions": [
                    {
                        "key": "stack_stability",
                        "name": "Stack Stability",
                        "description": "Did the stack remain standing for 3 seconds after release?",
                    },
                    {
                        "key": "ordering",
                        "name": "Color Ordering",
                        "description": "Were blocks stacked in the correct color order?",
                    },
                ],
            },
            "objects_list": ["red block", "green block", "blue block"],
            "setup_notes": "Scatter blocks randomly. Model should stack red → green → blue.",
            "created_by": manager.id,
        })
        created_any = created_any or created

        # ── DAgger Tasks ─────────────────────────────────────────────────
        dagger_pick, created = await get_or_create(db, Task, "name", "DAgger pick-place corrections", {
            "id": str(uuid.uuid4()),
            "description": "Intervene and correct the pick-place policy when it fails to grasp or drops objects",
            "task_type": "dagger",
            "robot_config": single_arm_so100_config,
            "model_id": model1.id,
            "intervention_conditions": {
                "triggers": ["grasp_failure", "drop", "collision", "timeout"],
                "timeout_secs": 30,
                "auto_resume_after_correction": True,
            },
            "objects_list": ["red cup", "tray"],
            "setup_notes": "Same setup as pick-place eval. Policy runs autonomously — intervene only on failure.",
            "created_by": manager.id,
        })
        created_any = created_any or created

        dagger_fold, created = await get_or_create(db, Task, "name", "DAgger towel folding", {
            "id": str(uuid.uuid4()),
            "description": "Provide corrections during bimanual towel folding when arms misalign or drop fabric",
            "task_type": "dagger",
            "robot_config": bimanual_arx_config,
            "model_id": model2.id,
            "intervention_conditions": {
                "triggers": ["misalignment", "drop", "collision"],
                "timeout_secs": 45,
                "auto_resume_after_correction": True,
            },
            "objects_list": ["hand towel"],
            "setup_notes": "Towel flat between arms. Model attempts fold — correct when grips slip.",
            "created_by": manager.id,
        })
        created_any = created_any or created

        # ── Collections ────────────────────────────────────────────────────
        collection1, created = await get_or_create(db, TaskCollection, "name", "Pick cup batch 1", {
            "id": str(uuid.uuid4()),
            "task_id": task1.id,
            "target_episodes": 50,
            "assigned_operator_id": operator.id,
            "assigned_station_id": station1.id,
            "status": "assigned",
            "priority": 3,
        })
        created_any = created_any or created

        collection2, created = await get_or_create(db, TaskCollection, "name", "Stack blocks batch 1", {
            "id": str(uuid.uuid4()),
            "task_id": task2.id,
            "target_episodes": 30,
            "assigned_operator_id": operator2.id,
            "assigned_station_id": station2.id,
            "status": "assigned",
            "priority": 1,
        })
        created_any = created_any or created

        towel_collection, created = await get_or_create(db, TaskCollection, "name", "Aloha paper towel batch 1", {
            "id": str(uuid.uuid4()),
            "task_id": task_towel.id,
            "target_episodes": 50,
            "dataset_name": "aloha-towel-fold",
            "assigned_operator_id": operator.id,
            "assigned_station_id": station2.id,
            "status": "assigned",
            "priority": 4,
        })
        created_any = created_any or created

        eval_collection, created = await get_or_create(db, TaskCollection, "name", "Eval pick-place — Operator User", {
            "id": str(uuid.uuid4()),
            "task_id": eval_task.id,
            "target_episodes": 0,
            "target_trials": 10,
            "assigned_operator_id": operator.id,
            "assigned_station_id": station1.id,
            "status": "assigned",
            "priority": 2,
        })
        created_any = created_any or created

        # New collections for added tasks
        drawer_collection, created = await get_or_create(db, TaskCollection, "name", "Drawer retrieval batch 1", {
            "id": str(uuid.uuid4()),
            "task_id": task_drawer.id,
            "target_episodes": 40,
            "assigned_operator_id": operator.id,
            "assigned_station_id": station1.id,
            "status": "assigned",
            "priority": 2,
        })
        created_any = created_any or created

        fold_collection, created = await get_or_create(db, TaskCollection, "name", "Towel folding batch 1", {
            "id": str(uuid.uuid4()),
            "task_id": task_fold.id,
            "target_episodes": 60,
            "assigned_operator_id": operator2.id,
            "assigned_station_id": station2.id,
            "status": "assigned",
            "priority": 2,
        })
        created_any = created_any or created

        sort_collection, created = await get_or_create(db, TaskCollection, "name", "Color sorting batch 1", {
            "id": str(uuid.uuid4()),
            "task_id": task_sort.id,
            "target_episodes": 80,
            "assigned_operator_id": operator.id,
            "assigned_station_id": station1.id,
            "status": "assigned",
            "priority": 1,
        })
        created_any = created_any or created

        eval_stacking_collection, created = await get_or_create(db, TaskCollection, "name", "Eval stacking v0.2 — Operator Two", {
            "id": str(uuid.uuid4()),
            "task_id": eval_stacking.id,
            "target_episodes": 0,
            "target_trials": 20,
            "assigned_operator_id": operator2.id,
            "assigned_station_id": station2.id,
            "status": "assigned",
            "priority": 3,
        })
        created_any = created_any or created

        dagger_pick_collection, created = await get_or_create(db, TaskCollection, "name", "DAgger pick-place — Operator User", {
            "id": str(uuid.uuid4()),
            "task_id": dagger_pick.id,
            "target_episodes": 100,
            "assigned_operator_id": operator.id,
            "assigned_station_id": station1.id,
            "status": "assigned",
            "priority": 4,
        })
        created_any = created_any or created

        dagger_fold_collection, created = await get_or_create(db, TaskCollection, "name", "DAgger towel fold — Operator Two", {
            "id": str(uuid.uuid4()),
            "task_id": dagger_fold.id,
            "target_episodes": 50,
            "assigned_operator_id": operator2.id,
            "assigned_station_id": station2.id,
            "status": "assigned",
            "priority": 3,
        })
        created_any = created_any or created

        # ── Camera Modules ─────────────────────────────────────────────────
        _, created = await get_or_create(db, CameraModule, "slug", "d405", {
            "id": str(uuid.uuid4()),
            "name": "Intel RealSense D405",
            "manufacturer": "Intel",
            "camera_type": "realsense",
            "default_width": 640,
            "default_height": 480,
            "default_fps": 30,
            "default_jpeg_quality": 85,
            "max_width": 1280,
            "max_height": 720,
            "max_fps": 90,
            "description": "Close-range depth camera, ideal for wrist-mount.",
        })
        created_any = created_any or created

        _, created = await get_or_create(db, CameraModule, "slug", "d435", {
            "id": str(uuid.uuid4()),
            "name": "Intel RealSense D435",
            "manufacturer": "Intel",
            "camera_type": "realsense",
            "default_width": 640,
            "default_height": 480,
            "default_fps": 30,
            "default_jpeg_quality": 85,
            "max_width": 1920,
            "max_height": 1080,
            "max_fps": 90,
            "description": "Wide FoV depth camera, ideal for overhead and environment views.",
        })
        created_any = created_any or created

        # ── Saved Robot Configs ────────────────────────────────────────────
        _, created = await get_or_create(db, SavedRobotConfig, "name", "Standard Single Arm (Wrist+Top)", {
            "id": str(uuid.uuid4()),
            "description": "Single arm setup with wrist and top cameras. Good starting point for most tasks.",
            "config": {
                "schema_version": 1,
                "robot_type": "single_arm",
                "arm_platform": None,
                "camera_preset": "single_wrist_top",
                "cameras": [
                    {"name": "wrist", "width": None, "height": None, "fps": None, "type": "generic", "jpeg_quality": None, "module_slug": None},
                    {"name": "top", "width": None, "height": None, "fps": None, "type": "generic", "jpeg_quality": None, "module_slug": None},
                ],
                "training_target": None,
                "model_template": "single_standard",
                "arm_dof": None,
                "custom_arm_name": None,
            },
            "created_by": manager.id,
        })
        created_any = created_any or created

        _, created = await get_or_create(db, SavedRobotConfig, "name", "ALOHA Bimanual", {
            "id": str(uuid.uuid4()),
            "description": "ALOHA-style bimanual setup with 4 cameras (high, low, left wrist, right wrist).",
            "config": {
                "schema_version": 1,
                "robot_type": "bimanual",
                "arm_platform": None,
                "camera_preset": "aloha_4cam",
                "cameras": [
                    {"name": "cam_left_wrist", "width": None, "height": None, "fps": None, "type": "generic", "jpeg_quality": None, "module_slug": None},
                    {"name": "cam_right_wrist", "width": None, "height": None, "fps": None, "type": "generic", "jpeg_quality": None, "module_slug": None},
                    {"name": "cam_high", "width": None, "height": None, "fps": None, "type": "generic", "jpeg_quality": None, "module_slug": None},
                    {"name": "cam_low", "width": None, "height": None, "fps": None, "type": "generic", "jpeg_quality": None, "module_slug": None},
                ],
                "training_target": None,
                "model_template": "aloha_bimanual",
                "arm_dof": None,
                "custom_arm_name": None,
            },
            "created_by": manager.id,
        })
        created_any = created_any or created

        # ── Collection-Operator assignments (junction table) ──────────────
        for col_id, op_id in [
            (collection1.id, operator.id),
            (collection1.id, operator2.id),
            (collection2.id, operator2.id),
            (eval_collection.id, operator.id),
            (drawer_collection.id, operator.id),
            (fold_collection.id, operator2.id),
            (sort_collection.id, operator.id),
            (eval_stacking_collection.id, operator2.id),
            (dagger_pick_collection.id, operator.id),
            (dagger_fold_collection.id, operator2.id),
        ]:
            exists = (await db.execute(
                select(CollectionOperator).where(
                    CollectionOperator.collection_id == col_id,
                    CollectionOperator.operator_id == op_id,
                )
            )).scalar_one_or_none()
            if not exists:
                db.add(CollectionOperator(
                    id=str(uuid.uuid4()),
                    collection_id=col_id,
                    operator_id=op_id,
                ))
                created_any = True

        # ── Shift Schedule ─────────────────────────────────────────────────
        from datetime import date, timedelta

        # Template: "Standard Week"
        template, created = await get_or_create(db, ShiftTemplate, "name", "Standard Week", {
            "id": str(uuid.uuid4()),
            "is_active": True,
            "created_by": manager.id,
        })
        created_any = created_any or created

        # Template entries: Op1 mornings Mon-Fri, Op2 afternoons Mon-Fri
        template_entries = [
            # Operator 1: morning shifts Mon-Fri
            *[{"day_of_week": d, "shift_type": "morning", "operator_id": operator.id} for d in range(5)],
            # Operator 2: afternoon shifts Mon-Fri
            *[{"day_of_week": d, "shift_type": "afternoon", "operator_id": operator2.id} for d in range(5)],
            # Both share Saturday morning
            {"day_of_week": 5, "shift_type": "morning", "operator_id": operator.id},
            {"day_of_week": 5, "shift_type": "morning", "operator_id": operator2.id},
        ]
        for entry in template_entries:
            exists = (await db.execute(
                select(ShiftTemplateEntry).where(
                    ShiftTemplateEntry.template_id == template.id,
                    ShiftTemplateEntry.day_of_week == entry["day_of_week"],
                    ShiftTemplateEntry.shift_type == entry["shift_type"],
                    ShiftTemplateEntry.operator_id == entry["operator_id"],
                )
            )).scalar_one_or_none()
            if not exists:
                db.add(ShiftTemplateEntry(
                    id=str(uuid.uuid4()),
                    template_id=template.id,
                    **entry,
                ))
                created_any = True

        # Concrete assignments for this week and next week
        today = date.today()
        monday = today - timedelta(days=today.weekday())  # This Monday

        assignments_data = []
        for week_offset in [0, 1]:  # this week + next week
            week_start = monday + timedelta(weeks=week_offset)
            for day_offset in range(5):  # Mon-Fri
                d = week_start + timedelta(days=day_offset)
                assignments_data.append({
                    "date": d, "shift_type": "morning",
                    "operator_id": operator.id, "source": "template",
                    "template_id": template.id, "created_by": manager.id,
                })
                assignments_data.append({
                    "date": d, "shift_type": "afternoon",
                    "operator_id": operator2.id, "source": "template",
                    "template_id": template.id, "created_by": manager.id,
                })
            # Saturday morning for both
            sat = week_start + timedelta(days=5)
            assignments_data.append({
                "date": sat, "shift_type": "morning",
                "operator_id": operator.id, "source": "template",
                "template_id": template.id, "created_by": manager.id,
            })
            assignments_data.append({
                "date": sat, "shift_type": "morning",
                "operator_id": operator2.id, "source": "template",
                "template_id": template.id, "created_by": manager.id,
            })

        # A couple of manual overrides
        # Op2 covers a night shift on Wednesday this week
        wed = monday + timedelta(days=2)
        assignments_data.append({
            "date": wed, "shift_type": "night",
            "operator_id": operator2.id, "source": "manual",
            "template_id": None, "created_by": manager.id,
            "notes": "Covering for maintenance window",
        })
        # Op1 has a manual afternoon override on Thursday
        thu = monday + timedelta(days=3)
        assignments_data.append({
            "date": thu, "shift_type": "afternoon",
            "operator_id": operator.id, "source": "manual",
            "template_id": None, "created_by": manager.id,
            "notes": "Double shift — high priority batch",
        })

        created_assignments = []
        for a_data in assignments_data:
            exists = (await db.execute(
                select(ShiftAssignment).where(
                    ShiftAssignment.date == a_data["date"],
                    ShiftAssignment.shift_type == a_data["shift_type"],
                    ShiftAssignment.operator_id == a_data["operator_id"],
                )
            )).scalar_one_or_none()
            if not exists:
                sa_obj = ShiftAssignment(id=str(uuid.uuid4()), **a_data)
                db.add(sa_obj)
                await db.flush()
                created_assignments.append(sa_obj)
                created_any = True
            else:
                created_assignments.append(exists)

        # Link some collections to shift assignments
        # Op1's morning shifts get "Pick cup batch 1" and "Color sorting batch 1"
        # Op2's afternoon shifts get "Stack blocks batch 1"
        for sa_obj in created_assignments:
            links_to_create = []
            if sa_obj.operator_id == operator.id and sa_obj.shift_type == "morning":
                links_to_create = [collection1.id, sort_collection.id]
            elif sa_obj.operator_id == operator2.id and sa_obj.shift_type == "afternoon":
                links_to_create = [collection2.id]

            for col_id in links_to_create:
                exists = (await db.execute(
                    select(ShiftCollectionLink).where(
                        ShiftCollectionLink.shift_assignment_id == sa_obj.id,
                        ShiftCollectionLink.collection_id == col_id,
                    )
                )).scalar_one_or_none()
                if not exists:
                    db.add(ShiftCollectionLink(
                        id=str(uuid.uuid4()),
                        shift_assignment_id=sa_obj.id,
                        collection_id=col_id,
                        assigned_by=manager.id,
                    ))
                    created_any = True

        # ── Backfill priorities on existing collections ───────────────────
        priority_map = {
            "Pick cup batch 1": 3,
            "Stack blocks batch 1": 1,
            "Aloha paper towel batch 1": 4,
            "Eval pick-place — Operator User": 2,
            "Drawer retrieval batch 1": 2,
            "Towel folding batch 1": 2,
            "Color sorting batch 1": 1,
            "Eval stacking v0.2 — Operator Two": 3,
            "DAgger pick-place — Operator User": 4,
            "DAgger towel fold — Operator Two": 3,
        }
        for col_name, prio in priority_map.items():
            row = (await db.execute(
                select(TaskCollection).where(TaskCollection.name == col_name)
            )).scalar_one_or_none()
            if row and row.priority != prio:
                row.priority = prio
                created_any = True

        await db.commit()

        if created_any:
            print("Seed data created successfully!")
        else:
            print("Seed data already exists -- nothing to do.")

        print("  Admin:      admin@teleop.local / admin123")
        print("  Manager:    manager@teleop.local / manager123")
        print("  Operator 1: operator@teleop.local / operator123")
        print("  Operator 2: operator2@teleop.local / operator123")


if __name__ == "__main__":
    asyncio.run(seed())
