# Testing Patterns

**Analysis Date:** 2026-02-22

## Test Framework (Backend)

**Runner:**
- pytest with `pytest-asyncio`
- Config: `teleop-manager/backend/pyproject.toml`

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

**Key dependencies:**
- `pytest-asyncio` — async test support (`asyncio_mode = "auto"` means no `@pytest.mark.asyncio` needed on most tests, though files still declare `pytestmark = pytest.mark.asyncio`)
- `httpx` — `AsyncClient` + `ASGITransport` for API integration tests
- `pytest_asyncio` — `@pytest_asyncio.fixture` for async fixtures

**Run Commands:**
```bash
# From teleop-manager/backend/
pytest tests/                          # Run all tests
pytest tests/unit/                     # Unit tests only
pytest tests/services/                 # Service/integration tests
pytest tests/ -v                       # Verbose output
pytest tests/ --noconftest             # Skip conftest (for import-only tests)
```

## Test File Organization

**Location:** Separate `tests/` directory at `teleop-manager/backend/tests/`

**Directory structure:**
```
tests/
├── conftest.py                        # Shared fixtures: DB, client, users, keypair
├── __init__.py
├── unit/                              # Pure unit tests (no DB, no HTTP)
│   ├── test_state_machines.py
│   ├── test_crypto.py
│   ├── test_core_infrastructure.py
│   └── test_dataset_aggregation.py
├── integration/                       # Multi-service workflow tests
│   └── test_integration_episode_workflow.py
└── services/                          # HTTP endpoint tests per service
    ├── auth/
    │   ├── test_auth.py
    │   └── test_password_reset.py
    ├── stations/
    │   ├── test_stations.py
    │   └── test_stations_approval.py
    ├── tasks/test_tasks.py
    ├── trials/test_trials.py
    ├── episodes/test_episodes.py
    ├── collections/test_collections.py
    ├── uploads/test_uploads.py
    ├── users/test_invitations.py
    ├── qc/
    │   ├── test_qc.py
    │   └── test_qc_assignments.py
    ├── hardware/test_models_for_station.py
    └── sync/test_sync.py
```

**Naming:**
- Test files: `test_{domain}.py` or `test_{domain}_{feature}.py`
- Test functions: `test_{action}_{scenario}()` — descriptive, verb-led

## Test Structure

### Service/Integration Tests

All service tests are `async def` functions. The module-level marker declares the intent even under `asyncio_mode = "auto"`:
```python
pytestmark = pytest.mark.asyncio

async def test_login_success(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/login", json={
        "email": "admin@test.com",
        "password": "password123",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert "access_token" in data
```

### Unit Tests with Classes

Pure unit tests use class grouping to organize related scenarios:
```python
class TestCollectionTransitions:
    def test_draft_to_assigned(self):
        validate_transition("draft", "assigned", COLLECTION_TRANSITIONS)

    def test_draft_to_completed_invalid(self):
        with pytest.raises(ValueError):
            validate_transition("draft", "completed", COLLECTION_TRANSITIONS)

    def test_completed_is_terminal(self):
        with pytest.raises(ValueError):
            validate_transition("completed", "draft", COLLECTION_TRANSITIONS)
```

Service tests are module-level functions (not classed), with private helper functions for setup.

### Docstrings in Tests

Include a one-line docstring describing the scenario being tested, especially for complex cases:
```python
async def test_auto_derive_all_pass(client: AsyncClient, seeded_users: dict):
    """All required conditions pass -> success, progress 1.0."""

async def test_auto_derive_partial_pass(client: AsyncClient, seeded_users: dict):
    """2/3 required conditions pass -> failure, progress ~0.667."""
```

Inline comments explain intent at critical assertion points:
```python
# New refresh token should differ (rotation)
assert data["refresh_token"] != refresh_token
```

## Fixtures

### Shared Fixtures (`tests/conftest.py`)

**Database:**
```python
TEST_DB_URL = os.environ.get(
    "TELEOP_TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/teleop_test",
)
_engine = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
_session_factory = async_sessionmaker(_engine, expire_on_commit=False)
```

`NullPool` is used to avoid asyncpg connection reuse issues. The DB is nuked and recreated at session start:
```python
@pytest_asyncio.fixture(scope="session", autouse=True)
async def setup_db():
    async with _engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await _engine.dispose()
```

**Dependency override:** The `get_db` FastAPI dependency is overridden to use the test session:
```python
async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
    async with _session_factory() as session:
        yield session

app.dependency_overrides[get_db] = _override_get_db
```

**Seeded users** (session-scoped — created once for the entire test run):
```python
@pytest_asyncio.fixture(scope="session")
async def seeded_users() -> dict:
    """Create admin, manager, and operator users. Returns dict with user info + tokens."""
    users = {}
    async with _session_factory() as db:
        for role in ("admin", "manager", "operator"):
            user_id = str(uuid.uuid4())
            user = User(
                id=user_id,
                email=f"{role}@test.com",
                display_name=f"Test {role.capitalize()}",
                password_hash=hash_password("password123"),
                role=role,
            )
            db.add(user)
            users[role] = {
                "id": user_id,
                "email": user.email,
                "token": create_access_token(user_id, role),
            }
        await db.commit()
    return users
```

**HTTP client** (function-scoped — fresh per test):
```python
@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", follow_redirects=True) as ac:
        yield ac
```

**Ed25519 keypair** (for station tests):
```python
@pytest.fixture
def ed25519_keypair() -> dict:
    signing_key = SigningKey.generate()
    verify_key = signing_key.verify_key
    return {
        "signing_key": signing_key,
        "public_key_b64": base64.b64encode(bytes(verify_key)).decode(),
        "sign": lambda data: base64.b64encode(signing_key.sign(data).signature).decode(),
    }
```

### Local Helper Functions

Private `_helper()` functions within test files handle repetitive setup. They are NOT pytest fixtures — they are regular async functions called from tests:
```python
async def _create_trial_prereqs(client: AsyncClient, token: str) -> str:
    """Create a task and collection; return collection_id."""
    task_resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Trial test task"},
        headers={"Authorization": f"Bearer {token}"},
    )
    task_id = task_resp.json()["id"]
    col_resp = await client.post(
        "/api/v1/collections",
        json={"task_id": task_id, "target_episodes": 5},
        headers={"Authorization": f"Bearer {token}"},
    )
    return col_resp.json()["id"]
```

Integration test helpers follow the same pattern and return a dict with all created IDs:
```python
async def _setup_approved_station(client, token, ed25519_keypair) -> dict:
    # ... returns {"station_id": ..., "collection_id": ..., "task_id": ...}
```

## Mocking

**Framework:** `unittest.mock` — `MagicMock`, `patch`

Used in unit tests that exercise code with external I/O (S3). Service/integration tests do NOT mock — they run against a real PostgreSQL test database.

**S3 mocking pattern:**
```python
from unittest.mock import MagicMock, patch

def _mock_s3_get(bucket, key_to_data):
    s3 = MagicMock()

    def get_object(Bucket, Key):
        if Key in key_to_data:
            body = MagicMock()
            body.read.return_value = key_to_data[Key]
            return {"Body": body}
        raise s3.exceptions.NoSuchKey({}, "NoSuchKey")

    s3.get_object = MagicMock(side_effect=get_object)
    s3.exceptions = MagicMock()
    s3.exceptions.NoSuchKey = type("NoSuchKey", (Exception,), {})
    return s3
```

**What to mock:**
- S3/MinIO client in unit tests for aggregation/upload logic
- External email service (implicitly — tests don't trigger real emails; `TELEOP_RATE_LIMIT_ENABLED=false` disables rate limiting)

**What NOT to mock:**
- Database — real PostgreSQL test DB via `TELEOP_TEST_DATABASE_URL`
- FastAPI app — real app mounted via `ASGITransport`
- Auth logic — real JWT creation/verification used in tests

## Rate Limiting

Tests disable rate limiting via environment variable set at the top of `conftest.py` before any imports:
```python
import os
os.environ.setdefault("TELEOP_RATE_LIMIT_ENABLED", "false")
```

## Test Types

### Unit Tests (`tests/unit/`)

Scope: Single function or class, no DB, no HTTP. Import directly from `core.*` and call synchronously or with `asyncio.run()`.

Examples:
- `test_state_machines.py` — `validate_transition()` with all edge cases per state machine
- `test_crypto.py` — Ed25519 sign/verify round-trip, tamper detection
- `test_core_infrastructure.py` — import verification and structural assertions (no DB required)
- `test_dataset_aggregation.py` — Parquet processing logic with mocked S3

### Service Tests (`tests/services/`)

Scope: Full HTTP round-trip through the real FastAPI app against a real test DB. Tests hit actual endpoints via `AsyncClient`.

Pattern: Auth token from `seeded_users["manager"]["token"]`, create prerequisite data via API calls, assert on response status and JSON body.

Always include negative cases (404, 403, 422) alongside happy-path tests:
```python
async def test_patch_trial_not_found(client: AsyncClient, seeded_users: dict):
    resp = await client.patch("/api/v1/trials/nonexistent-id", json={"result": "success"}, ...)
    assert resp.status_code == 404
```

Role enforcement tested directly:
```python
async def test_role_enforcement_operator_cannot_create_task(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.post("/api/v1/tasks", json={"name": "Test Task"}, headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403
```

### Integration Tests (`tests/integration/`)

Scope: Multi-step workflows that span multiple services. Simulate station data collection end-to-end (register station → approve → create collection → push sync events → verify episode state).

## Assertion Patterns

**HTTP responses:** Always assert status code before accessing body:
```python
assert resp.status_code == 201, resp.text  # Include body on failure for debugging
data = resp.json()
assert data["result"] == "success"
```

**Floating point:** Use `pytest.approx` or manual tolerance:
```python
assert abs(data["progress"] - 2.0 / 3.0) < 0.01
assert struct["timestamp"] == pytest.approx(i * 0.1)
```

**Exception assertions:**
```python
with pytest.raises(ValueError):
    validate_transition("completed", "draft", COLLECTION_TRANSITIONS)

with pytest.raises(ValueError, match="Unknown state"):
    validate_transition("nonexistent", "draft", COLLECTION_TRANSITIONS)
```

## Coverage

**Requirements:** Not enforced in CI configuration (no coverage threshold found). Coverage is not currently measured automatically.

**View coverage:**
```bash
pytest tests/ --cov=. --cov-report=html
```

## Frontend Testing

**Framework:** `bun test` (Bun's built-in test runner) per `teleop-manager/frontend/webapp/CLAUDE.md`:
```typescript
import { test, expect } from "bun:test";

test("hello world", () => {
  expect(1).toBe(1);
});
```

**Current state:** No frontend test files exist (`.test.ts`/`.test.tsx`/`.spec.ts` files not found). The webapp and station Tauri app have zero test coverage.

---

*Testing analysis: 2026-02-22*
