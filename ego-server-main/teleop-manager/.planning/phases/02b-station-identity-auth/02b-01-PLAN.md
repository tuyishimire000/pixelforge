---
phase: 02b-station-identity-auth
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - api/models/station.py
  - api/schemas/station.py
  - api/routers/stations.py
  - api/services/station_service.py
  - api/migrations/versions/  # new migration file
  - api/tests/test_stations_approval.py
autonomous: true

must_haves:
  truths:
    - "Station registration sets approval_status to pending, not approved"
    - "Admin can approve or reject a station via PATCH endpoint"
    - "StationResponse includes approval_status field"
  artifacts:
    - path: "api/models/station.py"
      provides: "approval_status column on Station model"
      contains: "approval_status"
    - path: "api/routers/stations.py"
      provides: "PATCH /{station_id}/approve endpoint"
      contains: "approve"
    - path: "api/schemas/station.py"
      provides: "approval_status in StationResponse"
      contains: "approval_status"
    - path: "api/services/station_service.py"
      provides: "register_station sets approval_status=pending"
      contains: "pending"
  key_links:
    - from: "api/routers/stations.py"
      to: "api/models/station.py"
      via: "Station.approval_status field"
      pattern: "approval_status"
    - from: "api/services/station_service.py"
      to: "api/models/station.py"
      via: "register_station sets pending"
      pattern: "approval_status.*pending"
---

<objective>
Add approval_status field to the Station model and create an admin approval endpoint so that TOFU-registered stations start as "pending" and require admin approval before full functionality.

Purpose: The station app needs a "pending approval" state per user decision. Currently register_station() sets status="offline" immediately with no approval workflow. This plan adds the missing API infrastructure.
Output: Station model with approval_status enum, updated register endpoint, new admin approve/reject endpoint, updated response schema.
</objective>

<execution_context>
@/home/mateoclean/.claude/get-shit-done/workflows/execute-plan.md
@/home/mateoclean/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@.planning/PROJECT.md
@.planning/ROADMAP.md
@.planning/STATE.md
@api/models/station.py
@api/schemas/station.py
@api/routers/stations.py
@api/services/station_service.py
@api/migrations/env.py
</context>

<tasks>

<task type="auto">
  <name>Task 1: Add approval_status to Station model and generate migration</name>
  <files>
    api/models/station.py
    api/schemas/station.py
    api/services/station_service.py
    api/migrations/versions/ (new migration)
  </files>
  <action>
1. In `api/models/station.py`, add `approval_status` column to Station model:
   ```python
   approval_status: Mapped[str] = mapped_column(
       Enum("pending", "approved", "rejected", name="approval_status", create_constraint=False),
       nullable=False,
       default="pending",
       server_default="pending",
   )
   ```
   Follow the existing pattern for enum columns (create_constraint=False, explicit create_type=False if needed per 01-01 decision). Place it after the `status` field.

2. In `api/schemas/station.py`, add `approval_status` field to `StationResponse`:
   ```python
   approval_status: str = "pending"
   ```

3. In `api/services/station_service.py`, update `register_station()` to explicitly set `approval_status="pending"`:
   ```python
   station = Station(
       ...
       approval_status="pending",
       ...
   )
   ```

4. Generate Alembic migration:
   ```bash
   cd api && alembic revision --autogenerate -m "add approval_status to stations"
   ```
   Review the generated migration. It must:
   - Create the `approval_status` enum type via `op.execute("CREATE TYPE approval_status AS ENUM ('pending', 'approved', 'rejected')")` in upgrade
   - Add the column with server_default='pending'
   - Drop the type in downgrade
   Follow the 01-01 decision: PostgreSQL enum types managed explicitly via op.execute() CREATE/DROP TYPE.

5. Run migration: `alembic upgrade head`
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/api && python -m pytest tests/ -x -q` -- all existing tests pass.
    Check migration applied: `alembic current` shows latest revision.
  </verify>
  <done>Station model has approval_status column defaulting to "pending". StationResponse includes approval_status. register_station sets approval_status="pending". Migration exists and applies cleanly.</done>
</task>

<task type="auto">
  <name>Task 2: Add admin approval endpoint and test</name>
  <files>
    api/routers/stations.py
    api/services/station_service.py
    api/tests/test_stations_approval.py
  </files>
  <action>
1. In `api/services/station_service.py`, add `approve_station()` function:
   ```python
   async def approve_station(
       db: AsyncSession,
       station: Station,
       approval_status: str,
   ) -> Station:
       """Set a station's approval status (approved or rejected)."""
       if approval_status not in ("approved", "rejected"):
           raise ValueError(f"Invalid approval_status: {approval_status}")
       station.approval_status = approval_status
       event = StationEvent(
           station_id=station.id,
           event_type=f"approval_{approval_status}",
           payload={"approval_status": approval_status},
       )
       db.add(event)
       await db.commit()
       await db.refresh(station)
       return station
   ```

2. In `api/routers/stations.py`, add the approve endpoint:
   ```python
   @router.patch("/{station_id}/approve", response_model=StationResponse)
   async def approve_station_endpoint(
       station_id: str,
       body: StationApprovalUpdate,
       db: AsyncSession = Depends(get_db),
       _user: User = Depends(require_role("admin")),
   ):
       result = await db.execute(select(Station).where(Station.id == station_id))
       station = result.scalar_one_or_none()
       if station is None:
           raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Station not found")
       updated = await approve_station(db, station, body.approval_status)
       return updated
   ```

3. In `api/schemas/station.py`, add:
   ```python
   class StationApprovalUpdate(BaseModel):
       approval_status: str  # "approved" or "rejected"
   ```

4. Create `api/tests/test_stations_approval.py` with tests:
   - Test: register_station sets approval_status="pending"
   - Test: admin can approve station (PATCH /{id}/approve with {"approval_status": "approved"})
   - Test: admin can reject station
   - Test: non-admin cannot approve (403)
   - Test: StationResponse includes approval_status field
   Follow existing test patterns (conftest.py fixtures, async tests with httpx).
  </action>
  <verify>
    Run `cd /home/mateoclean/Documents/GitHub/teleop-manager/api && python -m pytest tests/test_stations_approval.py -x -v` -- all tests pass.
    Run `python -m pytest tests/ -x -q` -- full suite passes (no regressions).
  </verify>
  <done>Admin can approve/reject stations via PATCH endpoint. Registration creates stations with pending status. Tests verify the complete workflow.</done>
</task>

</tasks>

<verification>
- `alembic current` shows latest migration
- `python -m pytest tests/ -x -q` passes (all tests including new approval tests)
- StationResponse model includes `approval_status` field
- `register_station()` creates stations with `approval_status="pending"`
- PATCH /{station_id}/approve endpoint exists and requires admin role
</verification>

<success_criteria>
- Station model has approval_status enum column (pending/approved/rejected)
- register_station sets approval_status="pending" on new registrations
- Admin-only PATCH endpoint changes approval status
- StationResponse includes approval_status in API output
- All tests pass including new approval workflow tests
</success_criteria>

<output>
After completion, create `.planning/phases/02b-station-identity-auth/02b-01-SUMMARY.md`
</output>
