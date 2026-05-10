# Testing Patterns

**Analysis Date:** 2026-02-06

## Test Framework

**Runner:**
- `pytest` (Python API and Dora operators)
- Version: `>=8.0.0` for API, `>=7.0.0` for Dora
- Config: `api/pyproject.toml` and `dora/pyproject.toml`

**Assertion Library:**
- Native pytest assertions: `assert resp.status_code == 200`
- HTTP response assertions: `assert data["access_token"] in data`
- Collection assertions: `assert isinstance(resp.json(), list)`

**Run Commands:**
```bash
pytest api/tests/                    # Run all API tests
pytest dora/tests/                   # Run Dora operator tests
pytest --asyncio-mode=auto api/      # Run async tests (auto mode configured)
pytest -v api/tests/test_auth.py    # Run specific test file with verbose output
```

## Test File Organization

**Location:**
- API tests: `api/tests/` (co-located with source, same package structure)
- Dora tests: `dora/tests/` (co-located with operators)
- Separate directory from source, not inter-mingled

**Naming:**
- Test files: `test_*.py` (e.g., `test_auth.py`, `test_crypto.py`, `test_stations.py`)
- Test functions: `test_*` (e.g., `test_login_success`, `test_heartbeat_valid_signature`)
- Fixture functions: descriptive names (e.g., `seeded_users`, `client`, `ed25519_keypair`, `dora_dataflow`)

**Structure:**
```
api/tests/
├── conftest.py           # Shared fixtures: DB, client, seeded users, crypto
├── test_auth.py          # Login, refresh, token validation, role enforcement
├── test_crypto.py        # Ed25519 signature verification
├── test_stations.py      # Station CRUD, TOFU registration, heartbeat, events
├── test_tasks.py         # Task CRUD operations
├── test_collections.py   # Collection CRUD
├── test_episodes.py      # Episode management
└── test_state_machines.py # State machine transitions

dora/tests/
├── conftest.py           # IPC test client, dataflow fixture
├── test_ipc_protocol.py  # Protocol message handling
└── test_ipc_schema.py    # Schema validation
```

## Test Structure

**Suite Organization:**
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
    assert "refresh_token" in data
```

**Patterns:**
- Module-level `pytestmark = pytest.mark.asyncio` for async tests
- Fixtures injected as function parameters
- Async test functions with `async def test_*()` signature
- Arrange-Act-Assert pattern: setup fixtures → make request → assert response

**Setup/Teardown:**
- Session-scoped fixtures for expensive resources: `@pytest.fixture(scope="session")` for DB, dataflow
- Autouse fixtures for automatic setup: `@pytest_asyncio.fixture(scope="session", autouse=True)` for `setup_db()`
- Fixture cleanup via yield: `yield` followed by cleanup code
- Database cleanup: drop all tables after test session completes

## Mocking

**Framework:** `unittest.mock` (standard library)

**Patterns:**
```python
# Dependency override pattern (FastAPI-specific)
app.dependency_overrides[get_db] = _override_get_db

# Custom mock client for non-HTTP protocols
class IpcTestClient:
    def send(self, message: dict):
        """Send newline-delimited JSON"""
        payload = json.dumps(message) + "\n"
        self.sock.sendall(payload.encode("utf-8"))

    def recv(self, timeout: Optional[float] = None) -> dict:
        """Receive length-prefixed JSON message"""
        # Read 4-byte length header, then message body
```

**What to Mock:**
- Database connection: override `get_db()` dependency to use test database session
- External services: IPC socket communication via custom test client
- HTTP clients: use AsyncClient from httpx for testing FastAPI endpoints
- Cryptographic operations: use actual NaCl library (don't mock crypto)

**What NOT to Mock:**
- Cryptographic libraries (test actual signing/verification): `test_sign_verify_roundtrip()` uses real Ed25519
- Password hashing (test actual bcrypt): `hash_password()` and `verify_password()` tested with real hashing
- Core business logic: test actual state transitions, validations
- Database models: test against real database schema (test DB)

## Fixtures and Factories

**Test Data:**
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

**Cryptographic Fixtures:**
```python
@pytest.fixture
def ed25519_keypair() -> dict:
    """Generate an Ed25519 signing keypair for tests."""
    signing_key = SigningKey.generate()
    verify_key = signing_key.verify_key
    return {
        "signing_key": signing_key,
        "public_key_b64": base64.b64encode(bytes(verify_key)).decode(),
        "sign": lambda data: base64.b64encode(signing_key.sign(data).signature).decode(),
    }
```

**HTTP Client:**
```python
@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
```

**Location:**
- All shared fixtures in `conftest.py` (auto-discovered by pytest)
- Test-specific factories inline in test files
- Database session factory in conftest with `async_sessionmaker`

## Coverage

**Requirements:** No enforced coverage target in pyproject.toml

**View Coverage:**
```bash
pytest --cov=api api/tests/        # Generate coverage report
pytest --cov=dora dora/tests/      # Coverage for Dora operators
```

## Test Types

**Unit Tests:**
- Scope: Individual functions and methods
- Approach: Direct function calls with prepared inputs
- Example: `test_sign_verify_roundtrip()` tests `verify_ed25519_signature()` directly
- Example: `test_tampered_message_rejected()` tests signature verification rejects tampered data
- No mocking of core crypto/hashing; test actual behavior

**Integration Tests:**
- Scope: API endpoints with database interaction
- Approach: Use AsyncClient to make HTTP requests, real test database
- Example: `test_login_success()` creates user, calls login endpoint, verifies tokens
- Example: `test_register_station()` registers station, checks database state, verifies response
- Database cleanup between test sessions (not between individual tests - session scope fixtures)

**E2E Tests:**
- Framework: Custom IPC test client for Dora dataflow
- Scope: Full dataflow communication protocol
- Example: `dora/tests/conftest.py` starts actual `dora` process, tests via socket protocol
- Approach: Start dataflow, connect via Unix socket, send/receive messages, verify state
- Skipped if `dora` CLI not available: `if not shutil.which("dora"): pytest.skip()`
- Skipped if `SKIP_INTEGRATION` env var set

## Common Patterns

**Async Testing:**
```python
# Module-level marker
pytestmark = pytest.mark.asyncio

# Async test function
async def test_login_success(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/login", json={...})
    assert resp.status_code == 200

# Async fixtures
@pytest_asyncio.fixture(scope="session", autouse=True)
async def setup_db():
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
```

**Error Testing:**
```python
# Invalid input handling
async def test_login_invalid_credentials(client: AsyncClient, seeded_users: dict):
    resp = await client.post("/api/v1/auth/login", json={
        "email": "admin@test.com",
        "password": "wrong",
    })
    assert resp.status_code == 401

# Missing resource
async def test_get_nonexistent_task(client: AsyncClient, seeded_users: dict):
    resp = await client.get(
        "/api/v1/tasks/nonexistent-id",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404

# Permission denied
async def test_role_enforcement_operator_cannot_create_task(client: AsyncClient, seeded_users: dict):
    token = seeded_users["operator"]["token"]
    resp = await client.post(
        "/api/v1/tasks",
        json={"name": "Test Task"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 403
```

**Signature Verification Testing:**
```python
async def test_heartbeat_valid_signature(client: AsyncClient, ed25519_keypair: dict):
    # Register station first
    reg_resp = await client.post("/api/v1/stations/register", json={...})
    station_id = reg_resp.json()["id"]

    # Create signed request
    body = json.dumps({"status": "active"}).encode()
    signature = ed25519_keypair["sign"](body)

    # Send with signature header
    resp = await client.post(
        f"/api/v1/stations/{station_id}/heartbeat",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": signature,
        },
    )
    assert resp.status_code == 200

async def test_heartbeat_invalid_signature_rejected(client: AsyncClient, ed25519_keypair: dict):
    # Same setup...
    resp = await client.post(
        f"/api/v1/stations/{station_id}/heartbeat",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Station-Signature": "aW52YWxpZHNpZ25hdHVyZQ==",  # invalid sig
        },
    )
    assert resp.status_code == 403
```

**Async Database Testing:**
```python
# Session-scoped DB setup
TEST_DB_URL = os.environ.get(
    "TELEOP_TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/teleop_test",
)
_engine = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
_session_factory = async_sessionmaker(_engine, expire_on_commit=False)

# Test uses override
async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
    async with _session_factory() as session:
        yield session

app.dependency_overrides[get_db] = _override_get_db
```

---

*Testing analysis: 2026-02-06*
