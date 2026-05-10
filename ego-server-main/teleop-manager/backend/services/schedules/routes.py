"""Shift schedule routes: templates, assignments, week view, and shift plans."""
import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from core.infrastructure.database import get_db
from core.domains.user.middleware import require_role
from core.models import User
from core.repository import (
    CollectionRepo,
    ShiftAssignmentRepo,
    ShiftCollectionLinkRepo,
    ShiftPlanOperatorRepo,
    ShiftPlanRepo,
    ShiftTemplateEntryRepo,
    ShiftTemplateRepo,
    UserRepo,
)
from core.domains.shift_schedule.schema import (
    ApplyTemplateRequest,
    ApplyTemplateResponse,
    BulkAssignmentCreate,
    BulkAssignmentResponse,
    ConflictDetail,
    ProductivityAnalyticsResponse,
    ScheduleConfigResponse,
    SetCollectionsRequest,
    SetPlanOperatorsRequest,
    SetShiftOperatorsRequest,
    ShiftAssignmentCreate,
    ShiftAssignmentResponse,
    ShiftCollectionLinkResponse,
    ShiftDetailResponse,
    ShiftPlanCreate,
    ShiftPlanOperatorResponse,
    ShiftPlanResponse,
    ShiftPlanUpdate,
    ShiftTemplateCreate,
    ShiftTemplateEntryResponse,
    ShiftTemplateResponse,
    ShiftTemplateUpdate,
    WeekScheduleResponse,
)
from core.infrastructure.config import settings
from services.schedules.workflows import (
    apply_template_to_week,
    compute_productivity_analytics,
    compute_shift_productivity,
    get_shift_labels,
)

router = APIRouter(tags=["schedules"])


# ---- Config ----


@router.get("/config", response_model=ScheduleConfigResponse)
async def get_schedule_config(
    _user: User = Depends(require_role("manager", "admin")),
):
    return ScheduleConfigResponse(
        facility_timezone=settings.facility_timezone,
        shift_windows=get_shift_labels(),
    )


# ---- Productivity Analytics ----


@router.get("/productivity", response_model=ProductivityAnalyticsResponse)
async def get_productivity_analytics(
    start_date: date = Query(..., description="Start date (inclusive)"),
    end_date: date = Query(..., description="End date (inclusive)"),
    category: str = Query("teleop", description="Shift category: teleop or ego"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    data = await compute_productivity_analytics(db, start_date, end_date, category)
    return ProductivityAnalyticsResponse(**data)


# ---- Templates ----


@router.get("/templates", response_model=list[ShiftTemplateResponse])
async def list_templates(
    category: str = Query("teleop", description="Shift category: teleop or ego"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    templates = await ShiftTemplateRepo.list(db)
    result = []
    for t in templates:
        if t.category != category:
            continue
        entries = await ShiftTemplateEntryRepo.list_by_template(db, t.id)
        result.append(ShiftTemplateResponse(
            id=t.id, name=t.name, is_active=t.is_active,
            category=t.category,
            created_by=t.created_by, created_at=t.created_at, updated_at=t.updated_at,
            entries=[ShiftTemplateEntryResponse.model_validate(e) for e in entries],
        ))
    return result


@router.post("/templates", response_model=ShiftTemplateResponse, status_code=status.HTTP_201_CREATED)
async def create_template(
    body: ShiftTemplateCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    template = await ShiftTemplateRepo.create(
        db, id=str(uuid.uuid4()), name=body.name, is_active=body.is_active,
        category=body.category, created_by=user.id,
    )
    entries = []
    if body.entries:
        entries = await ShiftTemplateEntryRepo.replace_for_template(
            db, template.id,
            [e.model_dump() for e in body.entries],
        )
    await db.commit()
    return ShiftTemplateResponse(
        id=template.id, name=template.name, is_active=template.is_active,
        category=template.category,
        created_by=template.created_by, created_at=template.created_at, updated_at=template.updated_at,
        entries=[ShiftTemplateEntryResponse.model_validate(e) for e in entries],
    )


@router.get("/templates/{template_id}", response_model=ShiftTemplateResponse)
async def get_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    template = await ShiftTemplateRepo.get(db, template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    entries = await ShiftTemplateEntryRepo.list_by_template(db, template_id)
    return ShiftTemplateResponse(
        id=template.id, name=template.name, is_active=template.is_active,
        category=template.category,
        created_by=template.created_by, created_at=template.created_at, updated_at=template.updated_at,
        entries=[ShiftTemplateEntryResponse.model_validate(e) for e in entries],
    )


@router.patch("/templates/{template_id}", response_model=ShiftTemplateResponse)
async def update_template(
    template_id: str,
    body: ShiftTemplateUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    template = await ShiftTemplateRepo.get(db, template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    updates = body.model_dump(exclude_unset=True, exclude={"entries"})
    if updates:
        template = await ShiftTemplateRepo.update(db, template_id, **updates)

    entries = await ShiftTemplateEntryRepo.list_by_template(db, template_id)
    if body.entries is not None:
        entries = await ShiftTemplateEntryRepo.replace_for_template(
            db, template_id,
            [e.model_dump() for e in body.entries],
        )

    await db.commit()
    await db.refresh(template)
    return ShiftTemplateResponse(
        id=template.id, name=template.name, is_active=template.is_active,
        category=template.category,
        created_by=template.created_by, created_at=template.created_at, updated_at=template.updated_at,
        entries=[ShiftTemplateEntryResponse.model_validate(e) for e in entries],
    )


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    deleted = await ShiftTemplateRepo.delete(db, template_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Template not found")
    await db.commit()


# ---- Week Schedule ----


@router.get("/week", response_model=WeekScheduleResponse)
async def get_week_schedule(
    start: date = Query(..., description="Week start date (Monday)"),
    category: str = Query("teleop", description="Shift category: teleop or ego"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    end = start + timedelta(days=6)
    assignments = await ShiftAssignmentRepo.list_for_week(db, start, end, category=category)

    # Batch-load operator names + roles
    operator_ids = list({a.operator_id for a in assignments})
    operators = await UserRepo.list_by_ids(db, operator_ids) if operator_ids else []
    op_name_map = {u.id: u.display_name for u in operators}
    op_role_map = {u.id: u.role for u in operators}

    # Batch-load collection links
    assignment_ids = [a.id for a in assignments]
    links = await ShiftCollectionLinkRepo.list_by_assignments(db, assignment_ids)
    links_map: dict[str, list] = {}
    for link in links:
        links_map.setdefault(link.shift_assignment_id, []).append(
            ShiftCollectionLinkResponse.model_validate(link)
        )

    # Cross-category conflicts: assignments in other categories for the same operators
    conflict_rows = await ShiftAssignmentRepo.list_cross_category_conflicts(db, start, end, category)
    conflict_op_ids = list({c.operator_id for c in conflict_rows} - set(operator_ids))
    if conflict_op_ids:
        conflict_ops = await UserRepo.list_by_ids(db, conflict_op_ids)
        for u in conflict_ops:
            op_name_map[u.id] = u.display_name
            op_role_map[u.id] = u.role

    return WeekScheduleResponse(
        week_start=start,
        category=category,
        assignments=[
            ShiftAssignmentResponse(
                id=a.id, date=a.date, shift_type=a.shift_type,
                category=a.category,
                operator_id=a.operator_id,
                operator_name=op_name_map.get(a.operator_id),
                operator_role=op_role_map.get(a.operator_id),
                source=a.source, template_id=a.template_id,
                notes=a.notes, created_by=a.created_by, created_at=a.created_at,
                collections=links_map.get(a.id, []),
            )
            for a in assignments
        ],
        cross_category_conflicts=[
            ShiftAssignmentResponse(
                id=c.id, date=c.date, shift_type=c.shift_type,
                category=c.category,
                operator_id=c.operator_id,
                operator_name=op_name_map.get(c.operator_id),
                operator_role=op_role_map.get(c.operator_id),
                source=c.source, template_id=c.template_id,
                notes=c.notes, created_by=c.created_by, created_at=c.created_at,
            )
            for c in conflict_rows
        ],
    )


# ---- Apply Template ----


@router.post("/apply-template", response_model=ApplyTemplateResponse)
async def apply_template(
    body: ApplyTemplateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    created, skipped_conflicts = await apply_template_to_week(db, body.template_id, body.week_start, user.id)
    await db.commit()

    # Load operator names + roles for response
    all_op_ids = list(
        {a.operator_id for a in created} | {c["operator_id"] for c in skipped_conflicts}
    )
    operators = await UserRepo.list_by_ids(db, all_op_ids) if all_op_ids else []
    op_name_map = {u.id: u.display_name for u in operators}
    op_role_map = {u.id: u.role for u in operators}

    conflicts = [
        ConflictDetail(
            operator_id=c["operator_id"],
            operator_name=op_name_map.get(c["operator_id"]),
            date=c["date"],
            shift_type=c["shift_type"],
            conflicting_category=c["conflicting_category"],
        )
        for c in skipped_conflicts
    ]

    return ApplyTemplateResponse(
        created=[
            ShiftAssignmentResponse(
                id=a.id, date=a.date, shift_type=a.shift_type,
                category=a.category,
                operator_id=a.operator_id,
                operator_name=op_name_map.get(a.operator_id),
                operator_role=op_role_map.get(a.operator_id),
                source=a.source, template_id=a.template_id,
                notes=a.notes, created_by=a.created_by, created_at=a.created_at,
            )
            for a in created
        ],
        conflicts=conflicts,
    )


# ---- Manual Assignments ----


@router.post("/assignments", response_model=ShiftAssignmentResponse, status_code=status.HTTP_201_CREATED)
async def create_assignment(
    body: ShiftAssignmentCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    if await ShiftAssignmentRepo.exists(db, body.date, body.shift_type, body.operator_id, category=body.category):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Assignment already exists for this date/shift/operator",
        )

    conflict_cat = await ShiftAssignmentRepo.exists_cross_category(
        db, body.date, body.shift_type, body.operator_id, body.category,
    )
    if conflict_cat:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Operator is already assigned to {conflict_cat} for this shift",
        )

    operator = await UserRepo.get(db, body.operator_id)
    assignment = await ShiftAssignmentRepo.create(
        db,
        id=str(uuid.uuid4()),
        date=body.date,
        shift_type=body.shift_type,
        operator_id=body.operator_id,
        category=body.category,
        source="manual",
        notes=body.notes,
        created_by=user.id,
    )
    await db.commit()
    return ShiftAssignmentResponse(
        id=assignment.id, date=assignment.date, shift_type=assignment.shift_type,
        category=assignment.category,
        operator_id=assignment.operator_id,
        operator_name=operator.display_name if operator else None,
        operator_role=operator.role if operator else None,
        source=assignment.source, template_id=assignment.template_id,
        notes=assignment.notes, created_by=assignment.created_by, created_at=assignment.created_at,
    )


@router.post("/assignments/bulk", response_model=BulkAssignmentResponse, status_code=status.HTTP_201_CREATED)
async def bulk_create_assignments(
    body: BulkAssignmentCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    created = []
    skipped = 0
    conflicts: list[ConflictDetail] = []
    for item in body.assignments:
        if await ShiftAssignmentRepo.exists(db, item.date, item.shift_type, item.operator_id, category=item.category):
            skipped += 1
            continue

        conflict_cat = await ShiftAssignmentRepo.exists_cross_category(
            db, item.date, item.shift_type, item.operator_id, item.category,
        )
        if conflict_cat:
            conflicts.append(ConflictDetail(
                operator_id=item.operator_id,
                date=item.date,
                shift_type=item.shift_type,
                conflicting_category=conflict_cat,
            ))
            continue

        assignment = await ShiftAssignmentRepo.create(
            db,
            id=str(uuid.uuid4()),
            date=item.date,
            shift_type=item.shift_type,
            operator_id=item.operator_id,
            category=item.category,
            source="manual",
            notes=item.notes,
            created_by=user.id,
        )
        created.append(assignment)
    await db.commit()

    # Enrich with operator names + roles
    all_op_ids = list({a.operator_id for a in created} | {c.operator_id for c in conflicts})
    operators = await UserRepo.list_by_ids(db, all_op_ids) if all_op_ids else []
    op_name_map = {u.id: u.display_name for u in operators}
    op_role_map = {u.id: u.role for u in operators}

    for c in conflicts:
        c.operator_name = op_name_map.get(c.operator_id)

    return BulkAssignmentResponse(
        created=[
            ShiftAssignmentResponse(
                id=a.id, date=a.date, shift_type=a.shift_type,
                category=a.category,
                operator_id=a.operator_id,
                operator_name=op_name_map.get(a.operator_id),
                operator_role=op_role_map.get(a.operator_id),
                source=a.source, template_id=a.template_id,
                notes=a.notes, created_by=a.created_by, created_at=a.created_at,
            )
            for a in created
        ],
        skipped=skipped,
        conflicts=conflicts,
    )


@router.delete("/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assignment(
    assignment_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    deleted = await ShiftAssignmentRepo.delete(db, assignment_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Assignment not found")
    await db.commit()


# ---- Shift Collection Links ----


@router.put("/assignments/{assignment_id}/collections", response_model=list[ShiftCollectionLinkResponse])
async def set_assignment_collections(
    assignment_id: str,
    body: SetCollectionsRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    assignment = await ShiftAssignmentRepo.get(db, assignment_id)
    if not assignment:
        raise HTTPException(status_code=404, detail="Assignment not found")

    links = await ShiftCollectionLinkRepo.replace_for_assignment(
        db, assignment_id, body.collection_ids, user.id,
    )
    await db.commit()
    return [ShiftCollectionLinkResponse.model_validate(link) for link in links]


# ---- Set Shift Operators ----


@router.put("/shift/{dt}/{shift_type}/operators", response_model=list[ShiftAssignmentResponse])
async def set_shift_operators(
    dt: date,
    shift_type: str,
    body: SetShiftOperatorsRequest,
    category: str = Query("teleop", description="Shift category: teleop or ego"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    # Load existing assignments for this shift slot
    existing = await ShiftAssignmentRepo.list_for_week(db, dt, dt)
    shift_existing = [a for a in existing if a.shift_type == shift_type and a.category == category]
    existing_by_op = {a.operator_id: a for a in shift_existing}

    desired = set(body.operator_ids)
    current = set(existing_by_op.keys())

    # Delete removed
    to_remove = [existing_by_op[op_id].id for op_id in (current - desired)]
    await ShiftAssignmentRepo.bulk_delete_by_ids(db, to_remove)

    # Check cross-category conflicts for newly added operators
    to_add = desired - current
    conflict_names = []
    for op_id in list(to_add):
        conflict_cat = await ShiftAssignmentRepo.exists_cross_category(db, dt, shift_type, op_id, category)
        if conflict_cat:
            to_add.discard(op_id)
            conflict_names.append((op_id, conflict_cat))

    if conflict_names and not to_add and not (desired & current):
        # All desired operators have conflicts and none are kept — hard error
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="All operators have cross-category conflicts",
        )

    # Create new
    created = []
    for op_id in to_add:
        assignment = await ShiftAssignmentRepo.create(
            db,
            id=str(uuid.uuid4()),
            date=dt,
            shift_type=shift_type,
            operator_id=op_id,
            category=category,
            source="manual",
            created_by=user.id,
        )
        created.append(assignment)

    # Kept assignments
    kept = [existing_by_op[op_id] for op_id in desired & current]

    await db.commit()
    all_assignments = kept + created

    # Enrich
    operator_ids = list({a.operator_id for a in all_assignments})
    operators = await UserRepo.list_by_ids(db, operator_ids) if operator_ids else []
    op_name_map = {u.id: u.display_name for u in operators}
    op_role_map = {u.id: u.role for u in operators}

    assignment_ids = [a.id for a in all_assignments]
    links = await ShiftCollectionLinkRepo.list_by_assignments(db, assignment_ids)
    links_map: dict[str, list] = {}
    for link in links:
        links_map.setdefault(link.shift_assignment_id, []).append(
            ShiftCollectionLinkResponse.model_validate(link)
        )

    return [
        ShiftAssignmentResponse(
            id=a.id, date=a.date, shift_type=a.shift_type,
            category=a.category,
            operator_id=a.operator_id,
            operator_name=op_name_map.get(a.operator_id),
            operator_role=op_role_map.get(a.operator_id),
            source=a.source, template_id=a.template_id,
            notes=a.notes, created_by=a.created_by, created_at=a.created_at,
            collections=links_map.get(a.id, []),
        )
        for a in all_assignments
    ]


# ---- Shift Detail ----


async def _enrich_plans(
    db: AsyncSession, plans, dt: date, shift_type: str,
) -> list[ShiftPlanResponse]:
    """Enrich shift plans with operators, collection names, and productivity."""
    if not plans:
        return []

    plan_ids = [p.id for p in plans]
    collection_ids = list({p.collection_id for p in plans})

    # Batch-load operators
    plan_operators = await ShiftPlanOperatorRepo.list_by_plans(db, plan_ids)
    op_ids_all = list({o.operator_id for o in plan_operators})
    users = await UserRepo.list_by_ids(db, op_ids_all) if op_ids_all else []
    user_map = {u.id: u.display_name for u in users}

    ops_by_plan: dict[str, list[ShiftPlanOperatorResponse]] = {}
    for o in plan_operators:
        ops_by_plan.setdefault(o.shift_plan_id, []).append(
            ShiftPlanOperatorResponse(
                id=o.id, shift_plan_id=o.shift_plan_id,
                operator_id=o.operator_id,
                operator_name=user_map.get(o.operator_id),
                assigned_by=o.assigned_by, assigned_at=o.assigned_at,
            )
        )

    # Batch-load collection + task names
    collections = await CollectionRepo.list_by_ids(db, collection_ids) if collection_ids else []
    from core.repository import TaskRepo
    task_ids = list({c.task_id for c in collections})
    tasks = await TaskRepo.list_by_ids(db, task_ids) if task_ids else []
    task_map = {t.id: t.name for t in tasks}
    coll_map = {c.id: (c.name, task_map.get(c.task_id)) for c in collections}

    # Productivity
    productivity = await compute_shift_productivity(
        db, dt, shift_type, collection_ids, op_ids_all,
    )

    result = []
    for p in plans:
        coll_name, t_name = coll_map.get(p.collection_id, (None, None))
        prod = productivity.get(p.collection_id, {"completed": 0, "duration": 0.0})
        result.append(ShiftPlanResponse(
            id=p.id, date=p.date, shift_type=p.shift_type,
            collection_id=p.collection_id,
            collection_name=coll_name, task_name=t_name,
            target_episodes=p.target_episodes,
            completed_episodes=prod["completed"],
            total_duration_secs=prod["duration"],
            notes=p.notes,
            operators=ops_by_plan.get(p.id, []),
            created_by=p.created_by, created_at=p.created_at,
        ))
    return result


@router.get("/shift/{dt}/{shift_type}", response_model=ShiftDetailResponse)
async def get_shift_detail(
    dt: date,
    shift_type: str,
    category: str = Query("teleop", description="Shift category: teleop or ego"),
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    # Existing assignments
    assignments = await ShiftAssignmentRepo.list_for_week(db, dt, dt)
    shift_assignments = [a for a in assignments if a.shift_type == shift_type and a.category == category]

    operator_ids = list({a.operator_id for a in shift_assignments})
    operators = await UserRepo.list_by_ids(db, operator_ids) if operator_ids else []
    op_name_map = {u.id: u.display_name for u in operators}
    op_role_map = {u.id: u.role for u in operators}

    assignment_ids = [a.id for a in shift_assignments]
    links = await ShiftCollectionLinkRepo.list_by_assignments(db, assignment_ids)
    links_map: dict[str, list] = {}
    for link in links:
        links_map.setdefault(link.shift_assignment_id, []).append(
            ShiftCollectionLinkResponse.model_validate(link)
        )

    assignment_responses = [
        ShiftAssignmentResponse(
            id=a.id, date=a.date, shift_type=a.shift_type,
            category=a.category,
            operator_id=a.operator_id,
            operator_name=op_name_map.get(a.operator_id),
            operator_role=op_role_map.get(a.operator_id),
            source=a.source, template_id=a.template_id,
            notes=a.notes, created_by=a.created_by, created_at=a.created_at,
            collections=links_map.get(a.id, []),
        )
        for a in shift_assignments
    ]

    # Plans
    plans = await ShiftPlanRepo.list_for_shift(db, dt, shift_type, category=category)
    plan_responses = await _enrich_plans(db, plans, dt, shift_type)

    # Cross-category conflicts for operators in this shift
    conflict_rows = await ShiftAssignmentRepo.list_cross_category_conflicts(db, dt, dt, category)
    # Filter to only this shift_type
    shift_conflicts = [c for c in conflict_rows if c.shift_type == shift_type]
    conflict_op_ids = list({c.operator_id for c in shift_conflicts} - set(operator_ids))
    if conflict_op_ids:
        conflict_ops = await UserRepo.list_by_ids(db, conflict_op_ids)
        for u in conflict_ops:
            op_name_map[u.id] = u.display_name
            op_role_map[u.id] = u.role

    return ShiftDetailResponse(
        date=dt, shift_type=shift_type,
        category=category,
        assignments=assignment_responses,
        plans=plan_responses,
        cross_category_conflicts=[
            ShiftAssignmentResponse(
                id=c.id, date=c.date, shift_type=c.shift_type,
                category=c.category,
                operator_id=c.operator_id,
                operator_name=op_name_map.get(c.operator_id),
                operator_role=op_role_map.get(c.operator_id),
                source=c.source, template_id=c.template_id,
                notes=c.notes, created_by=c.created_by, created_at=c.created_at,
            )
            for c in shift_conflicts
        ],
    )


# ---- Shift Plans CRUD ----


@router.post("/shift-plans", response_model=ShiftPlanResponse, status_code=status.HTTP_201_CREATED)
async def create_shift_plan(
    body: ShiftPlanCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    # Check uniqueness
    existing = await ShiftPlanRepo.list_for_shift(db, body.date, body.shift_type)
    if any(p.collection_id == body.collection_id for p in existing):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Plan already exists for this date/shift/collection",
        )

    # Default target from collection if not provided
    target = body.target_episodes
    if target == 0:
        coll = await CollectionRepo.get(db, body.collection_id)
        if coll and coll.target_episodes:
            target = coll.target_episodes

    plan = await ShiftPlanRepo.create(
        db,
        id=str(uuid.uuid4()),
        date=body.date,
        shift_type=body.shift_type,
        collection_id=body.collection_id,
        category=body.category,
        target_episodes=target,
        notes=body.notes,
        created_by=user.id,
    )
    await db.commit()

    enriched = await _enrich_plans(db, [plan], body.date, body.shift_type)
    return enriched[0]


@router.patch("/shift-plans/{plan_id}", response_model=ShiftPlanResponse)
async def update_shift_plan(
    plan_id: str,
    body: ShiftPlanUpdate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    plan = await ShiftPlanRepo.get(db, plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")

    updates = body.model_dump(exclude_unset=True)
    if updates:
        plan = await ShiftPlanRepo.update(db, plan_id, **updates)
    await db.commit()

    enriched = await _enrich_plans(db, [plan], plan.date, plan.shift_type)
    return enriched[0]


@router.delete("/shift-plans/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_shift_plan(
    plan_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_role("manager", "admin")),
):
    deleted = await ShiftPlanRepo.delete(db, plan_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Plan not found")
    await db.commit()


@router.put("/shift-plans/{plan_id}/operators", response_model=list[ShiftPlanOperatorResponse])
async def set_plan_operators(
    plan_id: str,
    body: SetPlanOperatorsRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("manager", "admin")),
):
    plan = await ShiftPlanRepo.get(db, plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")

    ops = await ShiftPlanOperatorRepo.replace_for_plan(
        db, plan_id, body.operator_ids, user.id,
    )
    await db.commit()

    # Enrich with names
    op_ids = [o.operator_id for o in ops]
    users = await UserRepo.list_by_ids(db, op_ids) if op_ids else []
    user_map = {u.id: u.display_name for u in users}

    return [
        ShiftPlanOperatorResponse(
            id=o.id, shift_plan_id=o.shift_plan_id,
            operator_id=o.operator_id,
            operator_name=user_map.get(o.operator_id),
            assigned_by=o.assigned_by, assigned_at=o.assigned_at,
        )
        for o in ops
    ]
