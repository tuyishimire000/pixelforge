"""
Production migration: mark existing tasks as legacy, complete collections, recreate with metadata.

Steps:
  1. Append " (legacy)" to all existing task names
  2. Set all associated collections to status="completed"
  3. Archive all legacy tasks (is_archived=True)
  4. Create new tasks with detailed metadata (same robot_config)

Usage:
  cd teleop-manager/backend
  PYTHONPATH=. python ../scripts/migrate-tasks-legacy.py --dry-run   # preview
  PYTHONPATH=. python ../scripts/migrate-tasks-legacy.py             # execute
"""
import asyncio
import argparse
import uuid
from datetime import datetime

from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import create_async_engine

DATABASE_URL = (
    "postgresql+asyncpg://neondb_owner:npg_N2bVg6IWoihs"
    "@ep-dry-glade-aigtniwu-pooler.c-4.us-east-1.aws.neon.tech/neondb?ssl=require"
    "&prepared_statement_cache_size=0"
)

MATEO_USER_ID = "72fa765a-3760-4388-8f0f-bb7712d27a96"

# ── Shared robot configs ─────────────────────────────────────────────────────

BIMANUAL_3CAM = {
    "schema_version": 1,
    "robot_type": "bimanual",
    "arm_platform": None,
    "camera_preset": "bimanual_3cam",
    "cameras": [
        {"name": "cam_left_wrist", "type": "generic", "fps": None, "width": None, "height": None, "module_slug": None, "jpeg_quality": None},
        {"name": "cam_right_wrist", "type": "generic", "fps": None, "width": None, "height": None, "module_slug": None, "jpeg_quality": None},
        {"name": "cam_high", "type": "generic", "fps": None, "width": None, "height": None, "module_slug": None, "jpeg_quality": None},
    ],
    "model_template": "bimanual_standard",
    "training_target": None,
    "arm_dof": None,
    "custom_arm_name": None,
}

SINGLE_ARM_WRIST_TOP = {
    "schema_version": 1,
    "robot_type": "single_arm",
    "arm_platform": None,
    "camera_preset": "single_wrist_top",
    "cameras": [
        {"name": "wrist", "type": "generic", "fps": None, "width": None, "height": None, "module_slug": None, "jpeg_quality": None},
        {"name": "top", "type": "generic", "fps": None, "width": None, "height": None, "module_slug": None, "jpeg_quality": None},
    ],
    "model_template": "single_standard",
    "training_target": None,
    "arm_dof": None,
    "custom_arm_name": None,
}

# ── New task definitions ─────────────────────────────────────────────────────

NEW_TASKS = [
    {
        "name": "Screw bottle cap",
        "description": (
            "Pick up a plastic bottle with one arm and screw the cap on tightly with the other arm. "
            "The bottle should be standing upright on the table. Grasp the bottle body firmly with one "
            "gripper to stabilize it, then pick up the cap with the other gripper and rotate it clockwise "
            "onto the bottle threads until snug. The cap should be fully seated with no visible gap."
        ),
        "task_type": "data_collection",
        "objects_list": ["plastic bottle", "bottle cap", "table"],
        "expected_action_sequence": [
            "reach bottle with left arm",
            "grasp bottle body to stabilize",
            "reach cap with right arm",
            "grasp cap",
            "align cap with bottle opening",
            "press down and rotate clockwise",
            "tighten until snug",
            "release both grippers",
        ],
        "setup_notes": (
            "Place a clean plastic water bottle (500ml) upright in the center of the workspace. "
            "Place the matching cap next to the bottle, about 10cm away. Ensure the bottle is dry "
            "so grippers don't slip. The bottle should be within comfortable reach of both arms."
        ),
        "robot_config": BIMANUAL_3CAM,
    },
    {
        "name": "Towel folding (bath towel)",
        "description": (
            "Fold a full-size bath towel in half lengthwise, then in half again widthwise, producing "
            "a neat rectangle. Both arms coordinate to grip opposite edges, lift, bring together, "
            "and press the fold flat. The final folded towel should be roughly aligned with neat edges."
        ),
        "task_type": "data_collection",
        "objects_list": ["bath towel", "table"],
        "expected_action_sequence": [
            "grip left edge of towel with left arm",
            "grip right edge of towel with right arm",
            "lift both edges simultaneously",
            "bring right edge over to meet left edge (lengthwise fold)",
            "press fold flat on table",
            "reposition grips to top and bottom edges",
            "bring bottom edge up to meet top edge (widthwise fold)",
            "press final fold flat",
            "release and straighten edges",
        ],
        "setup_notes": (
            "Lay a clean bath towel (~70x140cm) flat on the table, centered between both arms. "
            "Smooth out any wrinkles before starting. The towel should be oriented lengthwise "
            "(long edge parallel to the line between the two arms). Use a thin cotton towel — "
            "thick terry cloth is harder to fold cleanly."
        ),
        "robot_config": BIMANUAL_3CAM,
    },
    {
        "name": "Hand towel folding",
        "description": (
            "Fold a hand towel in half using both arms. Grip opposite edges, lift, bring together, "
            "and press flat. The folded towel should have aligned edges and lay flat on the table. "
            "This is the smaller, simpler version of the bath towel folding task."
        ),
        "task_type": "data_collection",
        "objects_list": ["hand towel", "table"],
        "expected_action_sequence": [
            "grip left edge of towel with left arm",
            "grip right edge of towel with right arm",
            "lift both edges simultaneously",
            "bring edges together to fold in half",
            "press fold flat on table",
            "release and adjust alignment if needed",
        ],
        "setup_notes": (
            "Lay a clean hand towel (~40x60cm) flat on the table, centered between both arms. "
            "Smooth out wrinkles before starting. Use a thin cotton hand towel for best results."
        ),
        "robot_config": BIMANUAL_3CAM,
    },
    {
        "name": "Tear paper towel",
        "description": (
            "Tear a single sheet off a paper towel roll and place it flat on the table. One arm "
            "stabilizes the roll while the other grips the leading sheet and pulls along the "
            "perforation to tear cleanly. The torn sheet should be placed flat, not crumpled."
        ),
        "task_type": "data_collection",
        "objects_list": ["paper towel roll", "paper towel holder", "table"],
        "expected_action_sequence": [
            "reach paper towel roll with stabilizing arm",
            "grip roll or holder to prevent rotation",
            "reach leading sheet edge with tearing arm",
            "grip paper towel sheet",
            "pull downward along perforation line",
            "tear sheet cleanly from roll",
            "place torn sheet flat on table",
            "release and smooth sheet",
        ],
        "setup_notes": (
            "Mount the paper towel roll on its holder, positioned between both arms. "
            "Ensure at least one sheet is hanging from the roll with the perforation visible. "
            "The holder should be stable and not wobble. Use a standard perforated paper towel "
            "roll (not select-a-size). Replace the roll when fewer than 5 sheets remain."
        ),
        "robot_config": BIMANUAL_3CAM,
    },
    {
        "name": "Pour tea into mug",
        "description": (
            "Pick up a tea kettle with one arm and carefully pour water into a mug held or "
            "stabilized by the other arm. The pour should be controlled — start slow, maintain a "
            "steady stream, and stop before the mug overflows. Fill the mug to approximately 75%% "
            "capacity. Set the kettle back down upright after pouring."
        ),
        "task_type": "data_collection",
        "objects_list": ["tea kettle", "ceramic mug", "water", "table"],
        "expected_action_sequence": [
            "reach mug with stabilizing arm",
            "grip mug handle or body to hold steady",
            "reach tea kettle handle with pouring arm",
            "grasp kettle handle firmly",
            "lift kettle and position over mug",
            "tilt kettle slowly to begin pouring",
            "maintain steady pour to ~75%% full",
            "tilt kettle back upright to stop pour",
            "return kettle to table",
            "release both grippers",
        ],
        "setup_notes": (
            "Fill the brown tea kettle with water from the bathroom (about half full — enough to "
            "pour into 2-3 mugs). Place the kettle on the right side of the workspace and the "
            "mug on the left side, both within reach of the arms. Use a ceramic mug (not paper). "
            "Keep a rag nearby for spills. If water spills during a pour, switch to the 'Clean "
            "liquid spill' task to wipe the table before continuing."
        ),
        "robot_config": BIMANUAL_3CAM,
    },
    {
        "name": "Clean liquid spill",
        "description": (
            "Wipe a liquid spill off the table surface using a cloth rag. One arm picks up the "
            "rag, the other can assist by holding the rag flat or steadying objects. Wipe in "
            "broad strokes across the spill area until the surface is dry. The table should be "
            "visibly clean and dry when done."
        ),
        "task_type": "data_collection",
        "objects_list": ["cloth rag", "liquid spill", "table"],
        "expected_action_sequence": [
            "reach rag with primary arm",
            "grasp rag",
            "position rag flat over spill area",
            "press down on table surface",
            "wipe in broad strokes across spill",
            "lift and reposition for uncovered areas",
            "repeat wiping until surface is dry",
            "place used rag aside",
        ],
        "setup_notes": (
            "Pour a small amount of water (about 50ml) onto the table surface to create a visible "
            "spill. Place a clean cloth rag or hand towel within arm reach. The spill should be "
            "within the workspace area. Do not use paper towels — use a cloth rag that the gripper "
            "can grasp firmly. This task pairs with 'Pour tea into mug' — switch to this task "
            "whenever a spill occurs during pouring."
        ),
        "robot_config": BIMANUAL_3CAM,
    },
    {
        "name": "Zip backpack",
        "description": (
            "Close an open backpack by pulling the zipper from one end to the other using both "
            "arms. One arm stabilizes the backpack body while the other grips the zipper pull and "
            "slides it along the zipper track. The backpack should be fully zipped closed at the "
            "end — no gaps in the zipper line."
        ),
        "task_type": "data_collection",
        "objects_list": ["backpack", "zipper pull", "table"],
        "expected_action_sequence": [
            "reach backpack with stabilizing arm",
            "grip backpack fabric near zipper start to hold steady",
            "reach zipper pull with zipping arm",
            "pinch zipper pull between gripper fingers",
            "pull zipper along track in one smooth motion",
            "continue pulling until fully closed",
            "release zipper pull",
            "release backpack",
        ],
        "setup_notes": (
            "Place one of the black backpacks on the table with the main compartment fully "
            "unzipped. Orient the backpack so the zipper track is facing upward and accessible "
            "to both arms. The zipper pull should be at the starting end (fully open position). "
            "Make sure the backpack is not stuffed too full — a partially empty backpack is "
            "easier to zip. If the zipper is stiff, work it by hand a few times first."
        ),
        "robot_config": BIMANUAL_3CAM,
    },
    {
        "name": "Table organization",
        "description": (
            "Pick up scattered objects from a messy table and place them in organized positions. "
            "Move a cup to one designated spot, a plate to another, and arrange remaining items "
            "neatly. The final arrangement should look tidy with items spaced evenly and aligned."
        ),
        "task_type": "data_collection",
        "objects_list": ["cup", "plate", "table"],
        "expected_action_sequence": [
            "survey table to identify object positions",
            "reach first object (cup)",
            "grasp cup",
            "place cup in designated position",
            "release cup",
            "reach second object (plate)",
            "grasp plate",
            "place plate in designated position",
            "release plate",
            "verify arrangement looks tidy",
        ],
        "setup_notes": (
            "Scatter a cup and a plate randomly on the table surface. They can be in any "
            "orientation. The target arrangement is: cup on the right side, plate on the left "
            "side, both centered front-to-back. Between episodes, re-scatter the items in "
            "different random positions to ensure variety in the demonstrations."
        ),
        "robot_config": SINGLE_ARM_WRIST_TOP,
    },
]


async def main(dry_run: bool = True):
    import json

    engine = create_async_engine(DATABASE_URL, echo=False, pool_size=1)

    # ── Step 1: Get all existing tasks ────────────────────────────────
    async with engine.connect() as conn:
        result = await conn.execute(text(
            "SELECT id, name FROM tasks ORDER BY created_at"
        ))
        existing_tasks = result.fetchall()
    print(f"\n{'[DRY RUN] ' if dry_run else ''}Found {len(existing_tasks)} existing tasks\n")

    # ── Step 2: Rename tasks → append " (legacy)" ────────────────────
    print("=== RENAMING TASKS ===")
    for task_id, task_name in existing_tasks:
        if "(legacy)" in task_name:
            print(f"  SKIP (already legacy): {task_name}")
            continue
        new_name = f"{task_name} (legacy)"
        print(f"  {task_name}  →  {new_name}")
        if not dry_run:
            async with engine.begin() as conn:
                await conn.execute(text(
                    "UPDATE tasks SET name = :new_name, updated_at = NOW() WHERE id = :task_id"
                ), {"new_name": new_name, "task_id": task_id})

    # ── Step 3: Complete all collections (batch update) ───────────────
    print("\n=== COMPLETING COLLECTIONS ===")
    async with engine.connect() as conn:
        result = await conn.execute(text(
            "SELECT tc.id, tc.name, tc.status, t.name as task_name "
            "FROM task_collections tc JOIN tasks t ON tc.task_id = t.id "
            "ORDER BY t.name, tc.name"
        ))
        collections = result.fetchall()

    col_ids_to_complete = []
    for col_id, col_name, col_status, task_name in collections:
        if col_status == "completed":
            print(f"  SKIP (already completed): {col_name}")
            continue
        print(f"  {col_status:12s} → completed  |  {col_name}")
        col_ids_to_complete.append(col_id)

    if not dry_run and col_ids_to_complete:
        async with engine.begin() as conn:
            await conn.execute(text(
                "UPDATE task_collections SET status = 'completed', updated_at = NOW() "
                "WHERE id = ANY(:ids)"
            ), {"ids": col_ids_to_complete})

    # ── Step 4: Archive legacy tasks (batch update) ───────────────────
    print("\n=== ARCHIVING LEGACY TASKS ===")
    task_ids_to_archive = []
    for task_id, task_name in existing_tasks:
        print(f"  Archiving: {task_name}")
        task_ids_to_archive.append(task_id)

    if not dry_run and task_ids_to_archive:
        async with engine.begin() as conn:
            await conn.execute(text(
                "UPDATE tasks SET is_archived = true, updated_at = NOW() WHERE id = ANY(:ids)"
            ), {"ids": task_ids_to_archive})

    # ── Step 5: Create new tasks with detailed metadata ──────────────
    print(f"\n=== CREATING {len(NEW_TASKS)} NEW TASKS ===")
    for task_def in NEW_TASKS:
        task_id = str(uuid.uuid4())
        print(f"  + {task_def['name']} ({task_id[:8]}...)")
        if not dry_run:
            async with engine.begin() as conn:
                await conn.execute(text("""
                    INSERT INTO tasks (id, name, description, task_type, objects_list,
                                       expected_action_sequence, setup_notes, robot_config,
                                       created_by, is_archived, created_at, updated_at)
                    VALUES (:id, :name, :description, :task_type, :objects_list,
                            :expected_action_sequence, :setup_notes, CAST(:robot_config AS jsonb),
                            :created_by, false, NOW(), NOW())
                """), {
                    "id": task_id,
                    "name": task_def["name"],
                    "description": task_def["description"],
                    "task_type": task_def["task_type"],
                    "objects_list": task_def["objects_list"],
                    "expected_action_sequence": task_def["expected_action_sequence"],
                    "setup_notes": task_def["setup_notes"],
                    "robot_config": json.dumps(task_def["robot_config"]),
                    "created_by": MATEO_USER_ID,
                })

    await engine.dispose()
    print(f"\n{'[DRY RUN] No changes made.' if dry_run else 'Done! All changes committed.'}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate existing tasks to legacy")
    parser.add_argument("--dry-run", action="store_true", default=False,
                        help="Preview changes without applying them")
    args = parser.parse_args()
    asyncio.run(main(dry_run=args.dry_run))
