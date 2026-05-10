"""Test fixtures: Postgres test DB, test client, seeded users + tokens."""
from __future__ import annotations

import base64
import os

# Disable rate limiting in tests
os.environ.setdefault("TELEOP_RATE_LIMIT_ENABLED", "false")
import uuid
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from dotenv import load_dotenv
from httpx import ASGITransport, AsyncClient
from nacl.signing import SigningKey
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from core.infrastructure.database import get_db
from gateway.main import app
from core.models import Base
from core.domains.user.model import User
from core.domains.user.auth import create_access_token, hash_password

# ---------------------------------------------------------------------------
# Test DB — NullPool avoids connection reuse issues with asyncpg
# ---------------------------------------------------------------------------

TEST_DB_URL = os.environ.get(
    "TELEOP_TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/teleop_test",
)

_engine = create_async_engine(TEST_DB_URL, echo=False, poolclass=NullPool)
_session_factory = async_sessionmaker(_engine, expire_on_commit=False)


@pytest_asyncio.fixture(scope="session", autouse=True)
async def setup_db():
    from sqlalchemy import text

    async with _engine.begin() as conn:
        # Nuclear reset: drop entire schema to clear stale enum types
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await _engine.dispose()


# ---------------------------------------------------------------------------
# SAVEPOINT / ROLLBACK per-test isolation
# ---------------------------------------------------------------------------

_current_test_session: AsyncSession | None = None


async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield the test's transactional session if available, else new session.

    During test execution, _current_test_session is set by the db_session
    fixture. The FastAPI get_db dependency yields this same session so that
    the API code and the test share one transaction (the SAVEPOINT).
    For session-scoped fixtures (seeded_users) that run before any test,
    _current_test_session is None, so we fall back to a fresh session.
    """
    if _current_test_session is not None:
        yield _current_test_session
    else:
        async with _session_factory() as session:
            yield session


app.dependency_overrides[get_db] = _override_get_db


@pytest_asyncio.fixture
async def _test_connection():
    """Function-scoped raw connection for SAVEPOINT isolation."""
    async with _engine.connect() as conn:
        yield conn


@pytest_asyncio.fixture(autouse=True)
async def _test_transaction(_test_connection):
    """Begin a transaction and rollback after each test."""
    trans = await _test_connection.begin()
    yield
    await trans.rollback()


@pytest_asyncio.fixture(autouse=True)
async def db_session(_test_connection, _test_transaction):
    """AsyncSession bound to the test connection with SAVEPOINT mode.

    join_transaction_mode="create_savepoint" means session.commit() commits
    to a SAVEPOINT (not the real transaction). The real transaction is rolled
    back by _test_transaction after the test.
    """
    global _current_test_session
    session = AsyncSession(
        bind=_test_connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )
    _current_test_session = session
    yield session
    _current_test_session = None
    await session.close()


# ---------------------------------------------------------------------------
# Seed users
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# HTTP client
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", follow_redirects=True) as ac:
        yield ac


# ---------------------------------------------------------------------------
# Ed25519 key pair for station tests
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Factory fixtures — create entities via the real API
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def task_factory(client: AsyncClient, seeded_users: dict):
    """Factory that creates tasks via the API. Returns async callable.

    Usage: task = await task_factory(name="My Task")
    """
    async def _create(
        name: str = "Test Task",
        task_type: str = "data_collection",
        role: str = "manager",
    ) -> dict:
        token = seeded_users[role]["token"]
        resp = await client.post(
            "/api/v1/tasks",
            json={"name": name, "task_type": task_type},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 201, f"task_factory failed: {resp.text}"
        return resp.json()
    return _create


@pytest_asyncio.fixture
async def collection_factory(client: AsyncClient, seeded_users: dict, task_factory):
    """Factory that creates collections linked to tasks. Auto-creates a task if none provided.

    Usage: col = await collection_factory(task_id="...") or col = await collection_factory()
    """
    async def _create(
        task_id: str | None = None,
        name: str | None = None,
        target_episodes: int = 5,
        role: str = "manager",
    ) -> dict:
        if task_id is None:
            task = await task_factory()
            task_id = task["id"]
        token = seeded_users[role]["token"]
        body: dict = {"task_id": task_id, "target_episodes": target_episodes}
        if name is not None:
            body["name"] = name
        resp = await client.post(
            "/api/v1/collections",
            json=body,
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 201, f"collection_factory failed: {resp.text}"
        return resp.json()
    return _create


@pytest_asyncio.fixture
async def episode_factory(client: AsyncClient, seeded_users: dict, collection_factory):
    """Factory that creates episodes. Auto-creates a collection if none provided.

    Usage: ep = await episode_factory(collection_id="...") or ep = await episode_factory()
    """
    _counter = 0

    async def _create(
        collection_id: str | None = None,
        role: str = "manager",
    ) -> dict:
        nonlocal _counter
        if collection_id is None:
            col = await collection_factory()
            collection_id = col["id"]
        token = seeded_users[role]["token"]
        resp = await client.post(
            "/api/v1/episodes",
            json={"collection_id": collection_id, "episode_index": _counter},
            headers={"Authorization": f"Bearer {token}"},
        )
        _counter += 1
        assert resp.status_code == 201, f"episode_factory failed: {resp.text}"
        return resp.json()
    return _create


@pytest_asyncio.fixture
async def upload_factory(client: AsyncClient, seeded_users: dict, episode_factory):
    """Factory that creates uploads. Auto-creates an episode if none provided.

    Usage: upload = await upload_factory(episode_id="...") or upload = await upload_factory()
    """
    async def _create(
        episode_id: str | None = None,
        role: str = "manager",
    ) -> dict:
        if episode_id is None:
            ep = await episode_factory()
            episode_id = ep["id"]
        token = seeded_users[role]["token"]
        resp = await client.post(
            "/api/v1/dataset-uploads",
            json={"episode_id": episode_id},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 201, f"upload_factory failed: {resp.text}"
        return resp.json()
    return _create


# ---------------------------------------------------------------------------
# Autouse mocks — prevent accidental external service calls
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _mock_email(monkeypatch):
    """Prevent accidental email sends in all tests.

    Patches resend.Emails.send to return a fake response.
    Tests that need to verify email behavior should use mocker
    to spy on or replace this with their own mock.
    """
    monkeypatch.setattr(
        "core.integrations.email.resend.Emails.send",
        lambda params: {"id": "mock-email-id"},
    )


@pytest.fixture(autouse=True)
def _mock_s3_safety(monkeypatch):
    """Prevent accidental real AWS/S3 calls in all tests.

    Sets fake AWS credentials so boto3 cannot accidentally authenticate
    with real AWS. Tests that need S3 (via moto's mock_aws) are unaffected
    because moto intercepts at the botocore level before credentials are used.
    """
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
