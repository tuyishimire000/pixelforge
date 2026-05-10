"""Test fixtures: Postgres test DB, test client, seeded users + tokens."""
import asyncio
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
from core.models import User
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


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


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


async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
    async with _session_factory() as session:
        yield session


app.dependency_overrides[get_db] = _override_get_db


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
