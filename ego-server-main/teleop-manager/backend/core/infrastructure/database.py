"""Async SQLAlchemy engine, session factory, and FastAPI dependency."""
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from core.infrastructure.config import settings

# Detect external connection pooler (Neon pooler, PgBouncer, etc.)
# Auto-detect from URL or use explicit TELEOP_DB_EXTERNAL_POOLER=true
_uses_external_pooler = (
    settings.db_external_pooler or "-pooler" in settings.database_url
)

if _uses_external_pooler:
    # External pooler (Neon, PgBouncer) handles server-side pooling.
    # Keep a small client-side pool to reuse TCP+TLS connections to the
    # pooler — NullPool would force a new connection per request (~500ms).
    # Disable asyncpg's prepared statement cache since PgBouncer in
    # transaction mode can route queries to different backends that don't
    # share prepared statements (causes InvalidCachedStatementError).
    engine = create_async_engine(
        settings.database_url,
        echo=False,
        pool_size=3,
        max_overflow=5,
        pool_pre_ping=False,
        pool_recycle=300,
        connect_args={
            "statement_cache_size": 0,
            "prepared_statement_cache_size": 0,
        },
    )
else:
    # Direct Postgres connection — use SQLAlchemy's QueuePool with
    # configurable pool sizing.  pool_pre_ping is intentionally OFF;
    # the lifespan warmup + pool_recycle keep connections fresh without
    # an extra round-trip on every checkout.
    engine = create_async_engine(
        settings.database_url,
        echo=False,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=False,
        pool_recycle=settings.db_pool_recycle,
    )
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session
