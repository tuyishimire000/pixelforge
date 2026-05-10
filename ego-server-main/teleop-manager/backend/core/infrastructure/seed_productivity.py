"""Seed realistic episode + QC data for testing the productivity dashboard.

Creates ~400 episodes across 30 days with distinct operator patterns:
  - Operator User:  high throughput, consistent, 80%+ QC pass, morning peaks
  - Operator Two:   moderate throughput, drops mid-week, ~65% QC pass, afternoon peaks
  - Operator Three: new hire ramp-up pattern, starts slow, improves over time
  - Operator Four:  part-time, only works 3 days/week, high quality when present

Also creates shift assignments for the past 4 weeks so category filtering works.

Run:  PYTHONPATH=backend python -m core.infrastructure.seed_productivity
"""
import asyncio
import random
import uuid
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.config import settings
from core.infrastructure.database import async_session_factory, engine
from core.models import (
    Base,
    Episode,
    QcResult,
    ShiftAssignment,
    Station,
    Task,
    TaskCollection,
    User,
)
from core.domains.user.auth import hash_password


# Reproducible randomness
random.seed(42)

FACILITY_TZ = ZoneInfo(settings.facility_timezone)

# ---------- Patterns ----------

# Per-operator episode generation profiles
OPERATOR_PROFILES = {
    # (display_name, email): {
    #   daily_base: average episodes on a normal workday,
    #   variance: random +/- range,
    #   peak_hours: which hours they're most active (facility tz),
    #   workdays: which days of week they work (0=Mon),
    #   qc_approve_pct: chance of "approved" QC status,
    #   qc_reject_pct: chance of "rejected",
    #   avg_duration: mean episode length in seconds,
    #   duration_spread: std-dev of duration,
    #   weekly_trend: multiplier per week (simulate ramp-up),
    #   mid_week_dip: if True, Wed/Thu have lower output (simulates fatigue),
    # }
    ("Operator User", "operator@teleop.local"): {
        "daily_base": 12,
        "variance": 3,
        "peak_hours": [9, 10, 11, 13, 14, 15],
        "workdays": [0, 1, 2, 3, 4, 5],
        "qc_approve_pct": 0.82,
        "qc_reject_pct": 0.08,
        "avg_duration": 28.0,
        "duration_spread": 6.0,
        "weekly_trend": [1.0, 1.0, 1.05, 1.1],
        "mid_week_dip": False,
    },
    ("Operator Two", "operator2@teleop.local"): {
        "daily_base": 8,
        "variance": 3,
        "peak_hours": [16, 17, 18, 19, 20, 21],
        "workdays": [0, 1, 2, 3, 4],
        "qc_approve_pct": 0.62,
        "qc_reject_pct": 0.18,
        "avg_duration": 34.0,
        "duration_spread": 10.0,
        "weekly_trend": [1.0, 0.9, 1.0, 0.95],
        "mid_week_dip": True,
    },
    ("Operator Three", "operator3@teleop.local"): {
        "daily_base": 4,
        "variance": 2,
        "peak_hours": [9, 10, 11, 14, 15],
        "workdays": [0, 1, 2, 3, 4],
        "qc_approve_pct": 0.55,
        "qc_reject_pct": 0.25,
        "avg_duration": 42.0,
        "duration_spread": 12.0,
        "weekly_trend": [0.5, 0.7, 0.9, 1.1],  # ramp-up
        "mid_week_dip": False,
    },
    ("Operator Four", "operator4@teleop.local"): {
        "daily_base": 10,
        "variance": 2,
        "peak_hours": [8, 9, 10, 11, 12],
        "workdays": [0, 2, 4],  # Mon, Wed, Fri only
        "qc_approve_pct": 0.90,
        "qc_reject_pct": 0.04,
        "avg_duration": 25.0,
        "duration_spread": 4.0,
        "weekly_trend": [1.0, 1.0, 1.0, 1.0],
        "mid_week_dip": False,
    },
}


async def get_or_create_user(db: AsyncSession, email: str, display_name: str) -> User:
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user:
        return user
    user = User(
        id=str(uuid.uuid4()),
        email=email,
        display_name=display_name,
        password_hash=hash_password("operator123"),
        role="operator",
        is_active=True,
        approval_status="approved",
    )
    db.add(user)
    await db.flush()
    return user


def pick_qc_status(profile: dict) -> str:
    r = random.random()
    if r < profile["qc_approve_pct"]:
        return "approved"
    if r < profile["qc_approve_pct"] + profile["qc_reject_pct"]:
        return "rejected"
    remaining = 1.0 - profile["qc_approve_pct"] - profile["qc_reject_pct"]
    if r < profile["qc_approve_pct"] + profile["qc_reject_pct"] + remaining * 0.5:
        return "needs_review"
    return "flagged"


async def seed_productivity():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with async_session_factory() as db:
        # Get existing station and a collection to attach episodes to
        station = (await db.execute(select(Station).limit(1))).scalar_one_or_none()
        if not station:
            print("No stations found. Run `python -m core.infrastructure.seed` first.")
            return

        # Get an existing task for creating collections
        task = (await db.execute(
            select(Task).where(Task.task_type == "data_collection").limit(1)
        )).scalar_one_or_none()
        if not task:
            print("No data_collection tasks found. Run seed first.")
            return

        # Get the manager user for shift assignment creation
        manager = (await db.execute(
            select(User).where(User.role == "manager")
        )).scalar_one_or_none()
        if not manager:
            print("No manager user found. Run seed first.")
            return

        # Check if we already seeded
        existing_count = (await db.execute(
            select(Episode).where(Episode.task_description == "productivity_seed")
        )).scalars().first()
        if existing_count:
            print("Productivity seed data already exists. Skipping.")
            return

        # Create a dedicated collection for seeded episodes
        seed_collection = TaskCollection(
            id=str(uuid.uuid4()),
            name="Productivity seed episodes",
            task_id=task.id,
            target_episodes=500,
            status="in_progress",
            priority=1,
        )
        db.add(seed_collection)
        await db.flush()

        # Date range: last 30 days
        today = date.today()
        start_date = today - timedelta(days=29)

        total_episodes = 0
        total_qc = 0
        episode_idx = 0  # Global counter — unique index shared across all operators

        for (display_name, email), profile in OPERATOR_PROFILES.items():
            user = await get_or_create_user(db, email, display_name)
            for day_offset in range(30):
                current_date = start_date + timedelta(days=day_offset)
                day_of_week = current_date.weekday()  # 0=Mon

                # Skip non-workdays
                if day_of_week not in profile["workdays"]:
                    continue

                # Determine week index (0-3)
                week_idx = min(day_offset // 7, 3)
                trend = profile["weekly_trend"][week_idx]

                # Mid-week dip
                dip = 1.0
                if profile["mid_week_dip"] and day_of_week in [2, 3]:
                    dip = 0.6

                # Daily episode count
                count = max(1, int(
                    (profile["daily_base"] + random.randint(-profile["variance"], profile["variance"]))
                    * trend * dip
                ))

                # Generate episodes spread across peak hours
                for i in range(count):
                    # Pick a random peak hour, add random minutes
                    hour = random.choice(profile["peak_hours"])
                    minute = random.randint(0, 59)
                    second = random.randint(0, 59)

                    local_dt = datetime.combine(
                        current_date, time(hour, minute, second), tzinfo=FACILITY_TZ
                    )
                    utc_dt = local_dt.astimezone(timezone.utc)

                    duration = max(5.0, random.gauss(
                        profile["avg_duration"], profile["duration_spread"]
                    ))

                    # Episode status: mostly completed, some flagged
                    ep_status = "completed" if random.random() < 0.92 else "flagged"

                    ep = Episode(
                        id=str(uuid.uuid4()),
                        collection_id=seed_collection.id,
                        station_id=station.id,
                        operator_id=user.id,
                        episode_index=episode_idx,
                        status=ep_status,
                        frame_count=int(duration * 30),
                        duration_secs=round(duration, 2),
                        task_description="productivity_seed",
                        created_at=utc_dt,
                        updated_at=utc_dt,
                    )
                    db.add(ep)
                    episode_idx += 1
                    total_episodes += 1

                    # QC result
                    qc_status = pick_qc_status(profile)
                    qc = QcResult(
                        id=str(uuid.uuid4()),
                        episode_id=ep.id,
                        status=qc_status,
                        alignment_score=round(random.uniform(0.6, 1.0), 3),
                        mean_jerk=round(random.uniform(0.01, 0.15), 4),
                        hz_variance=round(random.uniform(28.0, 31.0), 2),
                        created_at=utc_dt + timedelta(minutes=5),
                    )
                    db.add(qc)
                    total_qc += 1

            # Create shift assignments for this operator over the 4 weeks
            for day_offset in range(30):
                current_date = start_date + timedelta(days=day_offset)
                day_of_week = current_date.weekday()

                if day_of_week not in profile["workdays"]:
                    continue

                # Determine shift type from peak hours
                first_peak = profile["peak_hours"][0]
                if first_peak < 8:
                    shift_type = "night"
                elif first_peak < 16:
                    shift_type = "morning"
                else:
                    shift_type = "afternoon"

                exists = (await db.execute(
                    select(ShiftAssignment).where(
                        ShiftAssignment.date == current_date,
                        ShiftAssignment.shift_type == shift_type,
                        ShiftAssignment.operator_id == user.id,
                    )
                )).scalar_one_or_none()

                if not exists:
                    db.add(ShiftAssignment(
                        id=str(uuid.uuid4()),
                        date=current_date,
                        shift_type=shift_type,
                        operator_id=user.id,
                        category="teleop",
                        source="manual",
                        created_by=manager.id,
                    ))

        await db.commit()

        print(f"Seeded {total_episodes} episodes + {total_qc} QC results across 30 days.")
        print()
        print("Operator patterns you'll see in the dashboard:")
        print()
        print("  Operator User (operator@teleop.local):")
        print("    - HIGH throughput (~12 eps/day), morning peaks (9-15h)")
        print("    - Consistent across weeks, slight improvement over time")
        print("    - QC pass rate ~82%, short episodes (~28s avg)")
        print("    - Works Mon-Sat")
        print()
        print("  Operator Two (operator2@teleop.local):")
        print("    - MODERATE throughput (~8 eps/day), afternoon peaks (16-21h)")
        print("    - Mid-week dip on Wed/Thu (fatigue pattern)")
        print("    - Lower QC pass rate ~62%, longer episodes (~34s avg)")
        print("    - Works Mon-Fri")
        print()
        print("  Operator Three (operator3@teleop.local):")
        print("    - LOW starting, RAMPS UP over 4 weeks (new hire)")
        print("    - Week 1: ~2 eps/day → Week 4: ~5 eps/day")
        print("    - QC starts rough (~55%) but improves with volume")
        print("    - Longest episodes (~42s avg, still learning)")
        print()
        print("  Operator Four (operator4@teleop.local):")
        print("    - PART-TIME: Mon/Wed/Fri only")
        print("    - High throughput when present (~10 eps/day)")
        print("    - BEST quality: 90% QC pass, fast episodes (~25s)")
        print("    - Morning shift (8-12h)")
        print()
        print("Date range: {} to {}".format(start_date, today))
        print("Use 7d/14d/30d presets to see different slices.")


if __name__ == "__main__":
    asyncio.run(seed_productivity())
