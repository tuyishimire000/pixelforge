# Coding Conventions

**Analysis Date:** 2026-02-06

## Naming Patterns

**Files:**
- Lowercase with underscores for Python modules: `auth_service.py`, `robot_interface.py`
- Router files named by resource: `stations.py`, `tasks.py`, `episodes.py`
- Model files named by entity: `user.py`, `station.py`, `task.py`
- Schema files follow model structure: `auth.py`, `station.py`, `user.py`
- TypeScript/React files use PascalCase: `App.tsx`, `main.tsx`
- Test files prefixed with `test_`: `test_auth.py`, `test_crypto.py`

**Functions:**
- Lowercase with underscores (snake_case): `hash_password()`, `verify_password()`, `get_current_user()`
- Async functions prefixed with `async def`: `async def login()`, `async def heartbeat()`
- Dependency injection functions use `get_` prefix: `get_db()`, `get_current_user()`
- Setter/factory functions use `create_` prefix: `create_access_token()`, `create_refresh_token()`
- Utility functions in services: `register_station()`, `process_heartbeat()`, `log_station_event()`

**Variables:**
- Lowercase snake_case throughout: `user_id`, `refresh_token`, `motor_errors`
- Private attributes prefixed with `_`: `_error_stats`, `_connected`, `_smoothed_trigger`
- Boolean flags use descriptive names: `is_active`, `is_connected`, `enable_on_init`
- Database query results: `result`, `user`, `station` (singular, specific)

**Types:**
- Type annotations use modern Python syntax: `str | None`, `dict | None`, `list[str]`
- Enum classes use UPPERCASE constants: `class GripperType(Enum)` with `YAM_TEACHING_HANDLE`, `CRANK_4310`
- Exception classes follow naming: `RobotError`, `MotorCommunicationError`, `EncoderCommunicationError`
- Dataclass fields clearly named: `RobotState(joint_positions, joint_velocities, joint_efforts, gripper_position, timestamp)`

## Code Style

**Formatting:**
- No explicit linter configuration found (not using black, ruff, eslint)
- Follows PEP 8 style by convention
- 4-space indentation for Python
- Consistent whitespace and readability focus

**Linting:**
- No linting tools configured in pyproject.toml
- Code is manually maintained to be clean and readable
- TypeScript strict mode enabled in tsconfig.json: `"strict": true`, `"noUnusedLocals": true`, `"noUnusedParameters": true`

## Import Organization

**Order (Python):**
1. Standard library imports: `import asyncio`, `from datetime import datetime`, `from contextlib import asynccontextmanager`
2. Third-party library imports: `from fastapi import FastAPI`, `from sqlalchemy import select`, `import bcrypt`
3. Local application imports: `from api.config import settings`, `from api.database import get_db`, `from api.models.user import User`

**Path Aliases:**
- Absolute imports used throughout: `from api.routers import auth`
- No relative imports (`from .auth import router`)
- All imports refer to package root: `from api.*` not relative paths

## Error Handling

**Patterns:**
- FastAPI HTTP exceptions for API errors: `raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")`
- Custom exception classes for domain errors: `class RobotError(Exception)`, `class MotorCommunicationError(RobotError)`
- Try-except blocks with specific exception types:
  ```python
  try:
      payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
      return payload
  except JWTError:
      return None
  ```
- Safe variants for non-critical operations: `get_trigger_position_safe()` returns `None` instead of raising
- Error tracking in domain objects: `_error_stats: ErrorStats` tracks consecutive errors separately
- Callback-based error reporting: `on_error(component, message, exception)` pattern for monitoring

**Database errors:**
- `scalar_one_or_none()` pattern for safe single-row retrieval (returns None if not found)
- HTTP 404 raised explicitly when record not found
- Explicit None checks before use: `if user is None:` then `raise HTTPException(...)`

**Validation:**
- Pydantic models for request/response validation: `class LoginRequest(BaseModel): email: str; password: str`
- SQLAlchemy mapped columns with type hints: `email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)`
- Enum constraints on columns: `Enum("manager", "operator", "admin", name="user_role")`

## Logging

**Framework:** `logging` standard library or implicit console output

**Patterns:**
- Minimal logging observed in source code
- Exception messages include context: `f"Failed to read joint positions on {self.can_channel}: {e}"`
- Status transitions logged: `logging.info(f"motor_states: {motor_states}")` in robot initialization
- Error statistics tracked programmatically: `ErrorStats(motor_errors=0, encoder_errors=0, last_motor_error=None)`

## Comments

**When to Comment:**
- Module-level docstrings on all files: `"""FastAPI application factory."""`, `"""Auth router: login, refresh, me."""`
- Class docstrings describe purpose and key concepts: `"""Interface to I2RT YAM Pro robot arm."""`
- Complex algorithm explanations: gripper offset calculation in `robot_interface.py` has detailed comments explaining k-rotation calculation
- Setup/teardown phases labeled: `# --- Registration (TOFU) ---`, `# --- Heartbeat (station signature required) ---`
- State transition explanations: `# SDK gripper convention: 0.0 = closed, 1.0 = open`

**JSDoc/TSDoc:**
- Function docstrings for parameters and return values:
  ```python
  def __init__(
      self,
      can_channel: str = "can0",
      gripper_type: GripperType = GripperType.CRANK_4310,
      enable_on_init: bool = True,
      on_error: Optional[Callable[[str, str, Optional[Exception]], None]] = None,
  ):
      """Initialize robot interface.

      Args:
          can_channel: CAN interface name (e.g., "can0", "can1")
          gripper_type: Type of gripper attached
      """
  ```

## Function Design

**Size:**
- Small focused functions: `hash_password()`, `verify_password()` are 1-3 lines
- Service functions 5-20 lines typically: `create_access_token()`, `verify_password()`
- Complex methods allowed when domain logic requires: `_create_yam_robot()` is 150+ lines with internal helper
- Router endpoints 2-15 lines, delegating to service layer

**Parameters:**
- Use dependency injection in FastAPI endpoints: `async def login(body: LoginRequest, db: AsyncSession = Depends(get_db))`
- Optional parameters with defaults: `def __init__(self, enable_on_init: bool = True)`
- Type hints required: all parameters and return types annotated
- Callback parameters: `on_error: Optional[Callable[[str, str, Optional[Exception]], None]] = None`

**Return Values:**
- Async functions return awaitable types: `async def login() -> TokenResponse`
- Safe variants return Optional: `get_trigger_position_safe() -> Optional[float]`
- Tuple returns for related values: `create_refresh_token() -> tuple[str, datetime]`
- Dataclass returns for structured data: `RobotState(joint_positions, velocities, efforts, gripper_pos, timestamp)`
- Boolean success indicators: `def connect(self) -> bool`, `def move_to_position() -> bool`

## Module Design

**Exports:**
- Routers exported in `__init__.py`: `from api.routers import auth, collections, dashboard, episodes`
- Service functions imported directly: `from api.services.auth_service import create_access_token, verify_password`
- Models imported from modules: `from api.models.user import User, Session`
- Schemas imported explicitly: `from api.schemas.auth import LoginRequest, TokenResponse`

**Barrel Files:**
- `api/routers/__init__.py` not used (imports done selectively in main.py)
- `api/models/__init__.py` imports Base for re-export
- Services not barrel-exported, imported directly from modules

---

*Convention analysis: 2026-02-06*
