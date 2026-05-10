---
phase: quick
plan: 1
type: execute
wave: 1
depends_on: []
files_modified:
  - teleop-manager/backend/core/features/auth.py
  - teleop-manager/backend/core/features/__init__.py
  - teleop-manager/backend/api/routers/auth.py
  - .planning/phases/03-core-features/03-VERIFICATION.md
autonomous: true
requirements: [FEAT-02]
must_haves:
  truths:
    - "core/features/auth.py contains 6 async orchestrator functions: register_user, login, refresh_tokens, accept_invitation, request_password_reset, reset_password"
    - "Each orchestrator accepts db: AsyncSession as first parameter, plus domain-typed args (no Request, no Pydantic schemas)"
    - "Each orchestrator raises DomainError subclasses (ConflictError, NotFoundError, etc.) instead of HTTPException"
    - "api/routers/auth.py endpoints for these 6 workflows are thin: extract params from body, call orchestrator, return response"
    - "No multi-domain business logic remains inline in auth.py router (only /me and /me PATCH retain single-domain User logic)"
  artifacts:
    - path: "teleop-manager/backend/core/features/auth.py"
      provides: "Auth workflow orchestrators + pure helpers"
      exports: ["hash_password", "verify_password", "create_access_token", "create_refresh_token", "decode_access_token", "register_user", "login", "refresh_tokens", "accept_invitation", "request_password_reset", "reset_password"]
    - path: "teleop-manager/backend/api/routers/auth.py"
      provides: "Thin HTTP router delegating to core.features.auth"
  key_links:
    - from: "teleop-manager/backend/core/features/auth.py"
      to: "core.repository"
      via: "from core.repository import UserRepo, SessionRepo, InvitationRepo, PasswordResetRepo"
      pattern: "from core\\.repository import.*UserRepo.*SessionRepo"
    - from: "teleop-manager/backend/core/features/auth.py"
      to: "core.features.email"
      via: "from core.features.email import email_service"
      pattern: "from core\\.features\\.email import email_service"
    - from: "teleop-manager/backend/api/routers/auth.py"
      to: "core.features.auth"
      via: "import orchestrator functions"
      pattern: "from core\\.features\\.auth import.*(login|register_user|refresh_tokens|accept_invitation)"
---

<objective>
Extract 6 multi-domain auth workflow orchestrators from api/routers/auth.py inline logic into core/features/auth.py. These functions each touch 2+ domain models (User+Session, Invitation+User, User+PasswordReset) and belong in core/features/ per the Phase 3 goal.

Purpose: Close the VERIFICATION.md blocker gap (Truth 9 failed: "Router files contain only HTTP parameter extraction, auth/permission checks, and response formatting -- no inline business logic"). This is the only remaining Phase 3 gap.

Output: Updated core/features/auth.py with 6 orchestrators, thin auth router, updated VERIFICATION.md.
</objective>

<execution_context>
@/Users/mateicoldea/.claude/get-shit-done/workflows/execute-plan.md
@/Users/mateicoldea/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@.planning/STATE.md
@.planning/phases/03-core-features/03-VERIFICATION.md
@teleop-manager/backend/core/features/auth.py
@teleop-manager/backend/api/routers/auth.py
@teleop-manager/backend/core/features/exceptions.py
@teleop-manager/backend/core/features/__init__.py
@teleop-manager/backend/core/repository/__init__.py
</context>

<tasks>

<task type="auto">
  <name>Task 1: Add 6 auth workflow orchestrators to core/features/auth.py</name>
  <files>
    teleop-manager/backend/core/features/auth.py
    teleop-manager/backend/core/features/__init__.py
  </files>
  <action>
Add 6 async orchestrator functions to core/features/auth.py below the existing 5 pure helpers. Each function accepts `db: AsyncSession` as first parameter and plain Python types for remaining args (no FastAPI Request, no Pydantic models). Use DomainError subclasses from core.features.exceptions for error cases (the global handler in api/main.py already maps these to HTTP status codes).

Add these imports at the top of auth.py:
- `import logging`
- `from datetime import datetime, timezone` (datetime already partially imported -- ensure timezone is included)
- `from sqlalchemy.ext.asyncio import AsyncSession`
- `from core.features.exceptions import ConflictError, NotFoundError, PermissionError as DomainPermissionError`
- `from core.features.email import email_service`
- `from core.repository import UserRepo, SessionRepo, InvitationRepo, PasswordResetRepo`

Add `logger = logging.getLogger(__name__)` after imports.

**Function 1: `async def register_user(db, email, display_name, password) -> tuple[str, str]`**
- Check email uniqueness via `UserRepo.get_by_email(db, email)` -- raise `ConflictError("Email already registered")` if exists
- Create user via `UserRepo.create(db, email=email, display_name=display_name, password_hash=hash_password(password), role="operator", is_active=False, approval_status="pending")`
- `await db.commit()`
- Return `(user.id, "Registration submitted. Awaiting manager approval.")`

**Function 2: `async def login(db, email, password) -> dict`**
- Get user via `UserRepo.get_by_email(db, email)`
- If user is None or not verify_password(password, user.password_hash): raise `DomainPermissionError("Invalid credentials", code="INVALID_CREDENTIALS")`
- If not user.is_active: check approval_status:
  - "pending" -> raise `DomainPermissionError("Account pending approval", code="ACCOUNT_PENDING")`
  - "rejected" -> raise `DomainPermissionError("Account registration was rejected", code="ACCOUNT_REJECTED")`
  - else -> raise `DomainPermissionError("Account disabled", code="ACCOUNT_DISABLED")`
- Create access_token and refresh_token, create session, commit
- Return `{"access_token": access_token, "refresh_token": refresh_token}`

**Function 3: `async def refresh_tokens(db, refresh_token) -> dict`**
- Get session via `SessionRepo.get_by_refresh_token(db, refresh_token)` -- raise `DomainPermissionError("Invalid refresh token", code="INVALID_REFRESH_TOKEN")` if None
- Check expiry: if expired, delete session, commit, raise `DomainPermissionError("Refresh token expired", code="REFRESH_TOKEN_EXPIRED")`
- Get user via `UserRepo.get(db, session.user_id)` -- raise `DomainPermissionError("User not found or inactive", code="USER_INACTIVE")` if None or not active
- Delete old session, create new tokens, create new session, commit
- Return `{"access_token": new_access, "refresh_token": new_refresh}`

**Function 4: `async def accept_invitation(db, token, display_name, password) -> dict`**
- Get invitation via `InvitationRepo.get_by_token(db, token)` -- raise `NotFoundError("Invitation")` if None
- Check expiry: raise `DomainPermissionError("Invitation has expired", code="INVITATION_EXPIRED")` if expired
- Check already accepted: raise `DomainPermissionError("Invitation has already been accepted", code="INVITATION_USED")` if accepted_at is not None
- Check email uniqueness: raise `ConflictError("Email already registered")` if user exists with that email
- Create user with invitation.email, invitation.role, is_active=True, approval_status="approved"
- Mark invitation.accepted_at = datetime.now(timezone.utc), commit
- Create session tokens, create session, commit
- Return `{"access_token": access_token, "refresh_token": refresh_token}`

**Function 5: `async def request_password_reset(db, email) -> None`**
- Get user via `UserRepo.get_by_email(db, email)`
- If user exists and is active: create PasswordReset, commit, send email (catch and log exceptions)
- Always return None (no error even if email not found -- prevents enumeration)

**Function 6: `async def reset_password(db, token, new_password) -> None`**
- Get password_reset via `PasswordResetRepo.get_valid_by_token(db, token)` -- raise `NotFoundError("Password reset token")` if None
- Get user -- raise `NotFoundError("User")` if None or not active
- Update user.password_hash = hash_password(new_password)
- Mark password_reset.used_at = datetime.now(timezone.utc)
- Commit

Then update `core/features/__init__.py` to add the 6 new orchestrator names to the `from core.features.auth import (...)` block: `register_user, login, refresh_tokens, accept_invitation, request_password_reset, reset_password`.

Note on error code choice: Use DomainPermissionError (not HTTPException) for auth failures. The global handler maps PermissionError->403. For 401-semantics (invalid credentials, expired tokens), use DomainPermissionError with descriptive codes -- the router can catch these and re-raise as 401 HTTPException where the HTTP semantics demand 401 specifically (credentials wrong) vs 403 (account disabled). This keeps the orchestrator framework-independent while letting the router control HTTP status codes.

REVISED APPROACH for HTTP status code accuracy: Since the global DomainError handler maps PermissionError to 403 but several auth failures should be 401 (invalid credentials, invalid refresh token, expired refresh token, user inactive), the orchestrators should NOT raise DomainErrors for these auth-specific cases. Instead, define a simple AuthenticationError(DomainError) class at the top of auth.py (or in exceptions.py) with code "AUTH_ERROR", and have the router catch it and raise HTTPException(401). OR simpler: just raise ValueError with a descriptive message, and have the router catch ValueError and map to the right HTTP status.

SIMPLEST APPROACH (consistent with existing episode_lifecycle pattern which raises ValueError): Have orchestrators raise ValueError for auth failures (credentials, expired tokens, inactive accounts) -- the router catches and maps to 401/403/410. Raise ConflictError for email conflicts (global handler -> 409). Raise NotFoundError for missing resources (global handler -> 404). This matches how episode_lifecycle raises ValueError and the router maps it.
  </action>
  <verify>
Run: `cd teleop-manager && python -c "from core.features.auth import register_user, login, refresh_tokens, accept_invitation, request_password_reset, reset_password; print('All 6 orchestrators importable')"` -- must print success message.

Run: `cd teleop-manager && python -c "from core.features import register_user, login, refresh_tokens, accept_invitation, request_password_reset, reset_password; print('Re-exports work')"` -- must print success message.
  </verify>
  <done>
core/features/auth.py exports all 11 functions (5 original pure helpers + 6 new orchestrators). Each orchestrator accepts db: AsyncSession, uses Repo classes, raises appropriate errors. core/features/__init__.py re-exports all 6 new functions.
  </done>
</task>

<task type="auto">
  <name>Task 2: Rewire auth router to delegate to orchestrators and update VERIFICATION.md</name>
  <files>
    teleop-manager/backend/api/routers/auth.py
    .planning/phases/03-core-features/03-VERIFICATION.md
  </files>
  <action>
**Part A: Thin out api/routers/auth.py**

Update the import from core.features.auth to include all 6 orchestrators:
```python
from core.features.auth import (
    login as auth_login,
    register_user,
    refresh_tokens,
    accept_invitation as auth_accept_invitation,
    request_password_reset,
    reset_password as auth_reset_password,
    hash_password,
    verify_password,
)
```

Use aliases for `login`, `accept_invitation`, `reset_password` to avoid name collision with the router endpoint functions.

Remove imports that are no longer needed by the router (they moved to core):
- Remove `from core.features.email import email_service` (only used by request_password_reset, now in core)
- Remove `from core.repository import InvitationRepo, PasswordResetRepo, SessionRepo, UserRepo` (used by orchestrators, now in core)
- Remove `from datetime import datetime, timezone` (used by orchestrators, now in core)
- Keep `from api.models.user import User` (still needed for /me endpoint type hint)
- Keep `from api.schemas.auth import ...` (still needed for request/response models)
- Keep `from api.schemas.invitation import AcceptInviteRequest`
- Keep `from core.features.auth import hash_password, verify_password` (still used by update_profile)
- Keep `from core.repository import UserRepo` (still used by update_profile for email uniqueness check)

Rewrite each of the 6 endpoint functions to be thin delegators:

**register endpoint:**
```python
@router.post("/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def register(request: Request, body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    user_id, message = await register_user(db, body.email, body.display_name, body.password)
    return RegisterResponse(message=message, user_id=user_id)
```

**login endpoint:**
```python
@router.post("/login", response_model=TokenResponse)
@limiter.limit("10/minute")
async def login(request: Request, body: LoginRequest, db: AsyncSession = Depends(get_db)):
    try:
        tokens = await auth_login(db, body.email, body.password)
    except ValueError as e:
        detail = str(e)
        if "pending" in detail.lower():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
        if "rejected" in detail.lower():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
        if "disabled" in detail.lower():
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)
    return TokenResponse(**tokens)
```

**refresh endpoint:**
```python
@router.post("/refresh", response_model=TokenResponse)
@limiter.limit("10/minute")
async def refresh(request: Request, body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    try:
        tokens = await refresh_tokens(db, body.refresh_token)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))
    return TokenResponse(**tokens)
```

**accept_invitation endpoint:**
```python
@router.post("/accept-invite", response_model=TokenResponse)
@limiter.limit("10/minute")
async def accept_invitation(request: Request, body: AcceptInviteRequest, db: AsyncSession = Depends(get_db)):
    try:
        tokens = await auth_accept_invitation(db, body.token, body.display_name, body.password)
    except ValueError as e:
        detail = str(e)
        if "expired" in detail.lower():
            raise HTTPException(status_code=status.HTTP_410_GONE, detail=detail)
        if "already been accepted" in detail.lower():
            raise HTTPException(status_code=status.HTTP_410_GONE, detail=detail)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
    return TokenResponse(**tokens)
```
(NotFoundError and ConflictError are handled by the global DomainError handler automatically.)

**forgot_password endpoint:**
```python
@router.post("/forgot-password")
@limiter.limit("5/minute")
async def forgot_password(request: Request, body: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)):
    await request_password_reset(db, body.email)
    return {"message": "If your email is registered, you will receive password reset instructions."}
```

**reset_password endpoint:**
```python
@router.post("/reset-password")
@limiter.limit("10/minute")
async def reset_password(request: Request, body: ResetPasswordRequest, db: AsyncSession = Depends(get_db)):
    await auth_reset_password(db, body.token, body.password)
    return {"message": "Password has been reset successfully"}
```
(NotFoundError is handled by the global DomainError handler -> 404.)

Keep `/me` GET and `/me` PATCH endpoints unchanged -- they are single-domain (User only) and appropriately inline.

The router should shrink from ~284 lines to ~120 lines. No Repo imports needed except UserRepo (for update_profile email check). No datetime import needed. No email_service import needed.

**Part B: Update 03-VERIFICATION.md**

In the YAML frontmatter `gaps` section, change the first gap's `status` from `failed` to `resolved`. Add a `resolution` field: "Extracted 6 auth workflow orchestrators (register_user, login, refresh_tokens, accept_invitation, request_password_reset, reset_password) to core/features/auth.py. Router endpoints are now thin delegators."

In the Observable Truths table (Truth 9), change status from `FAILED` to `VERIFIED` and update Evidence to: "Auth workflow orchestrators extracted to core/features/auth.py. Router endpoints delegate to orchestrators -- each is 3-6 lines (param extraction + call + return). Only /me and PATCH /me retain inline single-domain User logic (acceptable -- single domain model)."

In the Requirements Coverage table, change FEAT-02 status from `PARTIALLY SATISFIED` to `SATISFIED` and update Evidence to include: "Auth multi-domain workflows (login, register, refresh, accept_invite, forgot/reset password) now extracted to core/features/auth.py."

Update the Anti-Patterns table: change the auth.py row severity from `BLOCKER` to `RESOLVED` and update Impact.

Update the Gaps Summary section to indicate the blocker is resolved.

Update the overall `status` in frontmatter from `gaps_found` to `verified` and `score` from `8/10` to `9/10` (Truth 10 remains partial/documented).
  </action>
  <verify>
Run: `cd teleop-manager && python -c "from api.routers.auth import router; print(f'Auth router loaded, {len(router.routes)} routes')"` -- must load without import errors.

Run: `cd teleop-manager && python -c "
from core.features.auth import register_user, login, refresh_tokens, accept_invitation, request_password_reset, reset_password
import inspect
for fn in [register_user, login, refresh_tokens, accept_invitation, request_password_reset, reset_password]:
    sig = inspect.signature(fn)
    assert 'db' in sig.parameters, f'{fn.__name__} missing db param'
    assert inspect.iscoroutinefunction(fn), f'{fn.__name__} not async'
print('All orchestrators are async with db param')
"` -- must pass all assertions.

Verify router has no multi-domain Repo imports (except UserRepo for update_profile):
Run: `grep -c "from core.repository import" teleop-manager/backend/api/routers/auth.py` -- should show 1 line (just UserRepo).

Verify no SessionRepo/InvitationRepo/PasswordResetRepo in router:
Run: `grep -E "(SessionRepo|InvitationRepo|PasswordResetRepo)" teleop-manager/backend/api/routers/auth.py` -- should return no results.
  </verify>
  <done>
auth.py router is a thin HTTP layer: each of the 6 workflow endpoints is 3-6 lines (extract body fields, call core orchestrator, return response). No multi-domain Repo imports remain in the router. VERIFICATION.md gap status updated from failed to resolved, overall status from gaps_found to verified.
  </done>
</task>

</tasks>

<verification>
1. All 11 auth functions importable from core.features.auth (5 pure + 6 orchestrators)
2. All 6 orchestrators re-exported from core.features.__init__
3. Auth router loads without errors and has same number of routes as before
4. Router file has zero imports of SessionRepo, InvitationRepo, PasswordResetRepo (moved to core)
5. Router file has no inline multi-domain business logic (only /me endpoints retain single-domain User logic)
6. VERIFICATION.md truth 9 status changed from FAILED to VERIFIED
7. VERIFICATION.md overall status changed from gaps_found to verified
</verification>

<success_criteria>
- core/features/auth.py contains 11 public functions (5 pure helpers + 6 async orchestrators)
- api/routers/auth.py endpoints are thin delegators (3-6 lines each for the 6 extracted workflows)
- No multi-domain inline logic remains in any router file
- Phase 3 VERIFICATION.md blocker gap resolved
- All imports and module loading succeed
</success_criteria>

<output>
After completion, create `.planning/quick/1-extract-auth-workflow-orchestrators-to-c/1-SUMMARY.md`
</output>
